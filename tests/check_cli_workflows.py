"""Integration checks with a supplied local test voice. Never uses the production library."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time


def check(executable, sample):
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp)
        env = dict(os.environ, TRANSCRIPTION_HOME=str(base / "Library"))
        media = base / "Medien"
        media.mkdir()
        original = media / ("Stimme" + sample.suffix)
        shutil.copyfile(sample, original)

        def call(command, /, fail=False, **args):
            result = subprocess.run([executable, command, "--json", "-"], env=env, input=json.dumps(args),
                                    capture_output=True, encoding="utf-8", timeout=240)
            assert bool(result.returncode) == fail, (command, result.stdout, result.stderr[-400:])
            return json.loads(result.stdout)

        def wait(key):
            for _ in range(150):
                state = call("task_status", task=key)
                if state["state"] not in {"starting", "running"}:
                    return state
                time.sleep(.5)
            raise TimeoutError(key)

        assert call("queue_update", add=[str(original)])[0]["path"] == str(original.resolve())
        call("queue_order", files=[str(original.resolve())])
        job = call("task_start", command="transcribe", arguments={"speakers": "1", "consume_queue": True})
        done = wait(job["task"])
        assert done["state"] == "done", done
        assert not call("queue")
        doc = call("results")["items"][0]
        id = doc["id"]
        transcript = call("transcript", id=id, regions=True)
        first = transcript["segments"]["items"][0]
        raw = Path(doc["outputs"]["markdown"]).read_text(encoding="utf-8")
        assert "timecodes: true" in raw and "source_file:" in raw and "model:" in raw
        call("edit", fail=True, id=id, operations=[{"op":"set", "segment":first["id"], "start":-2}])
        assert call("transcript", id=id)["revision"] == transcript["revision"]
        call("edit", id=id, expected=transcript["revision"], operations=[
            {"op":"name","speaker":"A","name":"Test"},
            {"op":"set","segment":first["id"],"speaker":"A","text":"Meine Testaufnahme"},
            {"op":"replace","replacements":{"Testaufnahme":"Probe"}}])
        call("edit", fail=True, id=id, expected=transcript["revision"], operations=[{"op":"detect_languages"}])
        call("export", id=id, refresh=True)
        assert "Meine Probe" in Path(doc["outputs"]["markdown"]).read_text(encoding="utf-8")
        call("history", id=id, action="undo")
        call("export", id=id, refresh=True)
        assert call("results", full_text=True, query="Meine Probe")["total"] == 0
        assert call("glossary_update", add=["Test", "Test"]) == ["Test"]
        assert call("glossary_update", remove=["Test"]) == []
        if sys.platform == "darwin":
            ref = {"id": id, "speaker": next(iter(doc["speakers"]))}
            call("voice_enroll", fail=True, name="Test", references=[ref], confirm=False)
            assert not call("voice_list")
            call("voice_enroll", name="Test", references=[ref], confirm=True)
            assert len(call("voice_list")["Test"]) == 1
            archive = str(base / "profile.json")
            call("voice_transfer", file=archive, action="export", confirm=True)
            call("voice_manage", action="rename", name="Test", target="Zwei", confirm=True)
            call("voice_manage", action="delete", name="Zwei", confirm=True)
            call("voice_transfer", file=archive, action="import", confirm=True)
            other = base / "Weitere"
            other.mkdir()
            shutil.copyfile(original, other / original.name)
            matches = call("voice_scan", folder=str(other))["matches"]
            assert matches and "vector" not in matches[0]
            assert len(call("voice_list")["Test"]) == 1
            call("voice_confirm", references=matches, confirm=True)
            assert len(call("voice_list")["Test"]) == 2
            assert not call("voice_scan", folder=str(other))["matches"]
        dest = base / "Verschoben"
        media.rename(dest)
        assert len(call("relink", folder=str(dest))["changes"]) == 1
        assert call("results", missing_only=True)["total"] == 1
        call("relink", folder=str(dest), confirm=True)
        assert call("results", missing_only=True)["total"] == 0
        job = call("task_start", command="transcribe", arguments={"files": [str(dest / original.name)], "speakers": "1"})
        call("task_cancel", task=job["task"])
        assert wait(job["task"])["state"] == "cancelled"
        print("Isolated transcription, queue, editing, voice, relink and task tests passed")


if __name__ == "__main__":
    check(sys.argv[1], Path(sys.argv[2]))
