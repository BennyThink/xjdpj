#!/usr/bin/env python3
# coding: utf-8

import asyncio
import json
import os
import pathlib
import random
import secrets
import shutil
import time
import uuid
import fcntl
from urllib.parse import urlparse

import aiofiles

from sanic import Sanic
from sanic.exceptions import HeaderNotFound
from sanic.handlers import ContentRangeHandler
from sanic.log import logger
from sanic.request import Request
from sanic.response import file, file_stream
from sanic.response import json as json_response
from sanic.response import raw

app = Sanic("XinJiangDaPanJi")
CHUNK_SIZE = 8 * 1024 * 1024
MAX_FILE_SIZE = 10 * 1024 * 1024 * 1024
app.config.REQUEST_MAX_SIZE = CHUNK_SIZE + 1024
app.config.REQUEST_TIMEOUT = 3600 * 2
app.config.LOG_LEVEL = "INFO"
app.config.PROXIES_COUNT = 1
KEY = os.getenv("KEY")
SAVED_PATH = pathlib.Path(__name__).parent.joinpath("saved")
SAVED_PATH.mkdir(exist_ok=True)
UPLOAD_PATH = SAVED_PATH.parent / "uploads"
UPLOAD_PATH.mkdir(exist_ok=True)


def authorized(request):
    supplied = request.headers.get("X-Upload-Key", "")
    return not KEY or secrets.compare_digest(supplied, KEY)


def session_path(upload_id):
    if len(upload_id) != 32 or any(c not in "0123456789abcdef" for c in upload_id):
        return None
    path = UPLOAD_PATH / upload_id
    return path if (path / "meta.json").is_file() else None


def session_meta(path):
    with (path / "meta.json").open() as f:
        return json.load(f)


def expected_size(meta, index):
    if index < 0 or index >= meta["total_chunks"]:
        return None
    return min(CHUNK_SIZE, meta["size"] - index * CHUNK_SIZE)


def finish_upload(path, meta):
    # The lock also serializes a chunk's final rename with completion across workers.
    with (path / "lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for index in range(meta["total_chunks"]):
            part = path / f"{index:06d}.part"
            if not part.is_file() or part.stat().st_size != expected_size(meta, index):
                return None
        name = f"{uuid.uuid4().hex[-12:]}{pathlib.Path(meta['filename']).suffix}"
        target = SAVED_PATH / name
        temporary = SAVED_PATH / f"{name}.uploading"
        try:
            with temporary.open("wb") as output:
                for index in range(meta["total_chunks"]):
                    with (path / f"{index:06d}.part").open("rb") as source:
                        shutil.copyfileobj(source, output, 1024 * 1024)
            if temporary.stat().st_size != meta["size"]:
                return None
            os.replace(temporary, target)
            return name
        finally:
            temporary.unlink(missing_ok=True)


@app.post("/api/uploads")
async def create_upload(request: Request):
    if not authorized(request):
        return json_response({"message": "Invalid key"}, status=403)
    data = request.json if request.content_type == "application/json" else None
    if not isinstance(data, dict):
        return json_response({"message": "Invalid upload metadata"}, status=400)
    filename, size = data.get("filename"), data.get("size")
    if (not isinstance(filename, str) or not filename or len(filename) > 255
            or pathlib.Path(filename).name != filename or filename in (".", "..")
            or type(size) is not int or not 0 < size <= MAX_FILE_SIZE):
        return json_response({"message": "Invalid filename or size"}, status=400)
    if shutil.disk_usage(SAVED_PATH).free < size * 2:
        return json_response({"message": "Insufficient disk space"}, status=507)
    upload_id = uuid.uuid4().hex
    path = UPLOAD_PATH / upload_id
    path.mkdir()
    meta = {"filename": filename, "size": size, "total_chunks": (size + CHUNK_SIZE - 1) // CHUNK_SIZE}
    (path / "meta.json").write_text(json.dumps(meta))
    return json_response({"upload_id": upload_id, "chunk_size": CHUNK_SIZE, "total_chunks": meta["total_chunks"]})


@app.get("/api/uploads/<upload_id:str>")
async def upload_status(request: Request, upload_id: str):
    if not authorized(request):
        return json_response({"message": "Invalid key"}, status=403)
    path = session_path(upload_id)
    if path is None:
        return json_response({"message": "Upload not found"}, status=404)
    meta = session_meta(path)
    received = [i for i in range(meta["total_chunks"])
                if (path / f"{i:06d}.part").is_file()
                and (path / f"{i:06d}.part").stat().st_size == expected_size(meta, i)]
    return json_response({"filename": meta["filename"], "size": meta["size"],
                          "chunk_size": CHUNK_SIZE, "received": received})


@app.put("/api/uploads/<upload_id:str>/chunks/<index:int>", stream=True)
async def upload_chunk(request: Request, upload_id: str, index: int):
    if not authorized(request):
        return json_response({"message": "Invalid key"}, status=403)
    path = session_path(upload_id)
    if path is None:
        return json_response({"message": "Upload not found"}, status=404)
    meta = session_meta(path)
    length = expected_size(meta, index)
    if length is None or request.content_type != "application/octet-stream":
        return json_response({"message": "Invalid chunk"}, status=400)
    if request.headers.get("content-length") != str(length):
        return json_response({"message": "Invalid chunk length"}, status=400)
    temporary = path / f"{index:06d}.{uuid.uuid4().hex}.tmp"
    count = 0
    try:
        async with aiofiles.open(temporary, "wb") as output:
            async for data in request.stream:
                count += len(data)
                if count > length:
                    return json_response({"message": "Chunk too large"}, status=413)
                await output.write(data)
        if count != length:
            return json_response({"message": "Incomplete chunk"}, status=400)
        def commit():
            with (path / "lock").open("a+b") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                if not (path / "meta.json").exists():
                    return False
                os.replace(temporary, path / f"{index:06d}.part")
                return True
        if not await asyncio.to_thread(commit):
            return json_response({"message": "Upload expired"}, status=404)
        return json_response({"received": index})
    finally:
        temporary.unlink(missing_ok=True)


@app.post("/api/uploads/<upload_id:str>/complete")
async def complete_upload(request: Request, upload_id: str):
    if not authorized(request):
        return json_response({"message": "Invalid key"}, status=403)
    path = session_path(upload_id)
    if path is None:
        return json_response({"message": "Upload not found"}, status=404)
    name = await asyncio.to_thread(finish_upload, path, session_meta(path))
    if name is None:
        return json_response({"message": "Missing or invalid chunks"}, status=409)
    await asyncio.to_thread(shutil.rmtree, path)
    parsed = urlparse(request.url)
    return json_response({"link": f"{parsed.scheme}://{parsed.netloc}/saved/{name}"})


def generate_fake_text() -> bytes:
    fake_flags = [
        "flag{you_fell_for_it}",
        "flag{try_harder_bro}",
        "flag{not_all_treasure_is_gold}",
        "flag{404_real_flag_not_found}",
        "flag{this_is_not_the_flag_you_are_looking_for}",
        "flag{nice_try_next_time_maybe}",
    ]

    taunts = [
        "# Wow, you really thought this would work? 😂",
        "# Nice try, script kiddie.",
        "# This is not the flag you're looking for.",
        "# You seem lost. Try StackOverflow.",
        "# Pro tip: use POST next time. Or don’t.",
        "# Your curiosity has been logged.",
        "# This will look great on the audit report!",
        "# You’re either very clever… or very, very not.",
        "# Accessing random files like it's 1999.",
    ]

    bait = f"SEED={secrets.token_hex(32)}\n"
    bait += f"SECRET_KEY={secrets.token_hex(64)}\n"
    bait += f"PASSWORD_HASH={secrets.token_hex(32)}\n"
    bait += f"ACCESS_TOKEN={secrets.token_urlsafe(48)}\n\n"

    bait += random.choice(fake_flags) + "\n"
    bait += "\n# This archive is confidential. Do not share.\n"
    bait += "\n" + "\n".join(random.sample(taunts, k=3)) + "\n"
    bait += "\nP.S. Real hackers don't use GET. 😉\n"

    return bait.encode("utf-8")


@app.route("/", methods=["GET"])
async def index(request):
    index_path = SAVED_PATH.resolve().parent.parent.joinpath("frontend/dist/index.html")
    return await file(index_path)


@app.route("/saved/<filename:path>", methods=["GET"])
async def download(request: Request, filename: str = ""):
    try:
        path = SAVED_PATH.joinpath(filename).resolve()
        path.relative_to(SAVED_PATH.resolve())
        if not path.exists():
            return json_response({"message": "File not found"}, status=404)
        headers = {"content-length": str(path.stat().st_size)}
        try:
            return await file_stream(path, headers=headers, _range=(ContentRangeHandler(request, path.stat())))
        except HeaderNotFound:
            return await file_stream(path, headers=headers)
    except ValueError:
        return raw(generate_fake_text(), status=200)


@app.route("/", methods=["POST"], name="upload1", stream=True)
@app.route("/api/upload", methods=["POST"], name="upload2", stream=True)
async def upload(request: Request):
    if not authorized(request):
        return json_response({"message": "Invalid key"}, status=403)
    return json_response({"message": "Use /api/uploads for chunked upload"}, status=410)


async def cleanup():
    while True:
        await asyncio.sleep(60)
        if app.m.name == "Sanic-Server-0-0":
            for item in SAVED_PATH.glob("*"):
                item: pathlib.Path  # 给 item 添加类型注解
                logger.info("Checking %s", item)
                if time.time() - item.stat().st_ctime > 2 * 24 * 3600:
                    logger.info("Cleaning up %s", item)
                    item.unlink()
            for item in UPLOAD_PATH.iterdir():
                if item.is_dir() and time.time() - item.stat().st_mtime > 24 * 3600:
                    await asyncio.to_thread(shutil.rmtree, item)


app.static("/static", "../frontend/dist/static", name="static")
app.static("/assets", "../frontend/dist/assets", name="assets")
app.static("/favicon.ico", "../frontend/dist/favicon.ico", name="favicon")


@app.before_server_start
async def setup(app, loop):
    if app.m.name == "Sanic-Server-0-0":
        app.add_task(cleanup())


if __name__ == "__main__":
    logger.info("Running with key: %s", KEY)
    # prod by default
    if os.getenv("ENV") == "dev":
        app.run(host="127.0.0.1", port=44777, debug=True, dev=True, auto_reload=True, access_log=True)
    else:
        app.run(host="127.0.0.1", port=44777, fast=True, access_log=True)
