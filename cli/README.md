# xjdpj CLI

Standard-library command-line uploader for [XinJiangDaPanJi](https://github.com/BennyThink/xjdpj).

```bash
pip install xjdpj
xjdpj 1.mp4 --host https://your-server.example --key your-key
```

After the package is published to PyPI, you can run it without installing it permanently:

```bash
uvx xjdpj 1.mp4 --host https://your-server.example --key your-key
```

Before publication, run the CLI from this repository instead:

```bash
uvx --from ./cli xjdpj 1.mp4 --host https://your-server.example --key your-key
```

Set `XJDPJ_HOST` and `XJDPJ_KEY` to avoid repeating options (the default host is `http://127.0.0.1:44777`):

```bash
export XJDPJ_HOST=https://your-server.example
export XJDPJ_KEY=your-key
uvx xjdpj 1.mp4
```

Use `--upload-id ID` to resume an interrupted upload. The command prints the upload ID to stderr and the final download URL to stdout.
