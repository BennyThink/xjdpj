"""Upload files to a XinJiangDaPanJi server using only the standard library."""

import argparse
import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def request_json(host, key, method, path, data=None, content_type=None):
    headers = {}
    if key:
        headers["X-Upload-Key"] = key
    if content_type:
        headers["Content-Type"] = content_type
    request = Request(host + path, data=data, headers=headers, method=method)
    try:
        with urlopen(request, timeout=3600) as response:
            return json.load(response)
    except HTTPError as error:
        try:
            message = json.load(error).get("message", error.reason)
        except (ValueError, AttributeError):
            message = error.reason
        raise RuntimeError(f"HTTP {error.code}: {message}") from error
    except URLError as error:
        raise RuntimeError(f"Connection failed: {error.reason}") from error


def upload(file, host, key, upload_id=None):
    size = file.stat().st_size
    if not size:
        raise ValueError("Empty files are not supported")

    if upload_id:
        status = request_json(host, key, "GET", f"/api/uploads/{upload_id}")
        if status["filename"] != file.name or status["size"] != size:
            raise ValueError("File name or size does not match the upload session")
        chunk_size = status["chunk_size"]
        received = set(status["received"])
    else:
        metadata = json.dumps({"filename": file.name, "size": size}).encode("utf-8")
        status = request_json(host, key, "POST", "/api/uploads", metadata, "application/json")
        upload_id = status["upload_id"]
        chunk_size = status["chunk_size"]
        received = set()
        print(f"Upload ID: {upload_id} (use --upload-id to resume)", file=sys.stderr)

    if not isinstance(chunk_size, int) or chunk_size <= 0 or chunk_size > 8 * 1024 * 1024:
        raise ValueError("Server returned an invalid chunk size")
    total = (size + chunk_size - 1) // chunk_size
    with file.open("rb") as source:
        for index in range(total):
            if index in received:
                continue
            source.seek(index * chunk_size)
            chunk = source.read(min(chunk_size, size - index * chunk_size))
            if not chunk:
                raise RuntimeError("File changed during upload")
            request_json(host, key, "PUT", f"/api/uploads/{upload_id}/chunks/{index}",
                         chunk, "application/octet-stream")
            print(f"Uploaded {index + 1}/{total} chunks", file=sys.stderr)

    result = request_json(host, key, "POST", f"/api/uploads/{upload_id}/complete", b"")
    return result["link"]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Upload a file to XinJiangDaPanJi")
    parser.add_argument("file", type=Path, help="file to upload")
    parser.add_argument("--host", default=os.getenv("XJDPJ_HOST", "http://127.0.0.1:44777"),
                        help="server URL (or XJDPJ_HOST)")
    parser.add_argument("--key", default=os.getenv("XJDPJ_KEY", ""),
                        help="upload key (or XJDPJ_KEY)")
    parser.add_argument("--upload-id", help="resume a previous upload session")
    args = parser.parse_args(argv)
    host = args.host.rstrip("/")
    parsed = urlsplit(host)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.path or parsed.query or parsed.fragment:
        parser.error("--host must be an http(s) origin without a path")
    if not args.file.is_file():
        parser.error(f"file does not exist: {args.file}")
    try:
        print(upload(args.file, host, args.key, args.upload_id))
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        parser.exit(1, f"xjdpj: {error}\n")


if __name__ == "__main__":
    main()
