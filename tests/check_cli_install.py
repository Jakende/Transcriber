"""End-to-end check of the actual installed binary using a disposable library."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def check(command):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        vtt = root / "Grüße aus München.vtt"
        vtt.write_text("WEBVTT\n\n00:00:00.000 --> 00:00:04.000\nAda: Guten Tag zusammen\n", encoding="utf-8")
        env = dict(os.environ, TRANSCRIPTION_HOME=temp)
        proc = subprocess.Popen([*command, "mcp", "--write"], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                text=True, encoding="utf-8")
        def call(method, params=None):
            data = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
            print(json.dumps(data), file=proc.stdin, flush=True)
            response = json.loads(proc.stdout.readline())
            assert "error" not in response, response
            return response["result"]

        def tool(name, **args):
            result = call("tools/call", {"name": name, "arguments": args})
            assert not result["isError"], result
            return json.loads(result["content"][0]["text"])

        try:
            assert call("initialize", {"protocolVersion": "2025-11-25"})["capabilities"]["tools"] == {}
            print('{"jsonrpc":"2.0","method":"notifications/initialized"}', file=proc.stdin, flush=True)
            names = {t["name"] for t in call("tools/list")["tools"]}
            assert "transcribe" in names and "download" not in names
            assert tool("results")["total"] == 0
            doc = tool("import_vtt", file=str(vtt))
            doc_id = doc["id"]
            original = tool("transcript", id=doc_id)
            sid = original["segments"]["items"][0]["id"]
            result = tool("edit", id=doc_id, operations=[{"op":"split","segment":sid}])
            assert result["segments"] == 2
            assert tool("history", id=doc_id, action="undo")["segments"] == 1
            assert tool("history", id=doc_id, action="redo")["segments"] == 2
            outputs = tool("export", id=doc_id, formats=["markdown","csv","srt","vtt","txt"])["outputs"]
            assert len(outputs) == 5 and all(Path(f).exists() for f in outputs.values())
            assert "source_file:" in Path(outputs["markdown"]).read_text(encoding="utf-8")
            tool("archive", ids=[doc_id])
            assert tool("results", archived="active")["total"] == 0
            tool("archive", ids=[doc_id], restore=True)
            vtt.unlink()
            assert tool("archive_missing")["count"] == 1
            tool("archive_missing", confirm=True)
            tool("archive_missing", confirm=True, undo=True)
            assert tool("results", archived="active")["total"] == 1
            tool("trash", id=doc_id, confirm=True)
            tool("trash", id=doc_id, confirm=True, restore=True)
            assert tool("glossary_update", add=["München"]) == ["München"]
            assert tool("settings_update", values={"language":"en"})["values"]["language"] == "en"
            assert tool("results")["total"] == 1
            print("CLI/MCP installation check passed")
        finally:
            proc.stdin.close()
            assert proc.wait(timeout=60) == 0


if __name__ == "__main__":
    check(sys.argv[1:])
