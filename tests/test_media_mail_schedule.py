import datetime as dt
import shutil
import subprocess
import time
from zoneinfo import ZoneInfo

import pytest

from hh import config, guard, mailer, media, schedule, store

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


def _clip(path, w, h, seconds=2, volume=0.5):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=black:s={w}x{h}:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-af", f"volume={volume}",
                    "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)],
                   check=True)


@needs_ffmpeg
def test_spec_check_pass_and_fail(tmp_path, setcfg):
    good = tmp_path / "HEKAYAHAUS_20261218_Reel_01_v1.mp4"
    _clip(good, 1080, 1920)
    lufs = media.loudness(str(good))
    setcfg("editing.loudness_target_lufs", lufs)  # make the tone count as on-target
    r = media.spec_check(str(good), "instagram_reel")
    assert r["ok"], r["failures"]
    assert r["probe"]["width"] == 1080 and r["human_signoff_needed"]

    wide = tmp_path / "bad name.mp4"
    _clip(wide, 1280, 720)
    r = media.spec_check(str(wide), "instagram_reel")
    assert not r["ok"]
    joined = " ".join(r["failures"])
    assert "naming rule" in joined and "Aspect" in joined


@needs_ffmpeg
def test_scan_finds_new_files_once(tmp_path):
    root = tmp_path / "raw"
    (root / "BombayNaan").mkdir(parents=True)
    _clip(root / "BombayNaan" / "IMG_0001.mp4", 320, 568, 1)
    first = media.scan([str(root)])
    assert len(first) == 1 and first[0]["client"] == "BombayNaan"
    assert media.scan([str(root)]) == []


def test_next_version_name():
    assert media.next_version("Bombay Naan", "2026-12-18", "Reel", 1) == "BOMBAYNAAN_20261218_Reel_01_v1.mp4"
    with store.tx() as c:
        c.execute("INSERT INTO edit_versions(client, file_name, status, at) VALUES ('x', 'BOMBAYNAAN_20261218_Reel_01_v2.mp4', 'in_edit', 0)")
    assert media.next_version("Bombay Naan", "2026-12-18", "Reel", 1).endswith("_v3.mp4")


def test_email_send_through_local_smtp(setcfg, monkeypatch, approved):
    aiosmtpd = pytest.importorskip("aiosmtpd.controller")
    from aiosmtpd.handlers import Message

    got = []

    class Keep(Message):
        def handle_message(self, message):
            got.append(message)

    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    ctl = aiosmtpd.Controller(Keep(), hostname="127.0.0.1", port=port)
    ctl.start()
    try:
        setcfg("mail.smtp_host", "127.0.0.1")
        setcfg("mail.smtp_port", port)
        setcfg("mail.username", "hello@hekayahaus.com")
        setcfg("mail.starttls", False)
        monkeypatch.setenv("HH_MAIL_PASSWORD", "unused")
        from hh.servers import sales

        body = "Hi Sara, this is the HekayaHaus assistant (AI). Short note about your JVC opening."
        aid = approved()
        t = sales.clear_send("email", "sara@example.com", body, "cold", lead_id="31", approval_id=aid)
        assert t["cleared"]
        r = sales.send_email(t["ticket"], "sara@example.com", "Your JVC opening", body)
        assert r["sent"], r
        time.sleep(0.3)
        assert got and got[0]["To"] == "sara@example.com"
        again = sales.send_email(t["ticket"], "sara@example.com", "Your JVC opening", body)
        assert again["sent"] is False
    finally:
        ctl.stop()


def test_gst_to_ist_conversion():
    ist = ZoneInfo("Asia/Kolkata")
    assert schedule.to_local("08:00", None, "Asia/Dubai", ist)[:2] == (9, 30)
    # 01:00 GST on Monday is Sunday afternoon in New York: weekday shifts back.
    h, m, wd = schedule.to_local("01:00", 1, "Asia/Dubai", ZoneInfo("America/New_York"))
    assert wd == 0 and h in (16, 17)


def test_calendar_entries_and_plist():
    job = {"at": ["10:00", "15:00"], "days": "mon-sat"}
    entries = schedule.calendar_entries(job, "Asia/Dubai", ZoneInfo("Asia/Kolkata"))
    assert len(entries) == 12 and {e["Weekday"] for e in entries} == {1, 2, 3, 4, 5, 6}
    assert {(e["Hour"], e["Minute"]) for e in entries} == {(11, 30), (16, 30)}
    p = schedule.plist_for("inbound-check", {"every_minutes": 5, "between": ["08:00", "23:00"]},
                           config.root(), "/x/hh", "/usr/bin")
    assert p["StartInterval"] == 300 and p["ProgramArguments"] == ["/x/hh", "run", "inbound-check"]


def test_every_job_has_a_prompt_and_dry_run_works():
    for name in schedule.jobs():
        prompt = schedule.prompt_for(name)
        assert "Nobody is watching" in prompt and len(prompt) > 200, name
    r = schedule.run("daily-report", force=True, dry_run=True)
    assert "-p" in r["cmd"] and "<prompt>" in r["cmd"]


def test_window_and_kill_switch():
    job = {"every_minutes": 5, "between": ["08:00", "23:00"]}
    gst = ZoneInfo("Asia/Dubai")
    assert schedule.in_window(job, dt.datetime(2026, 12, 18, 9, 0, tzinfo=gst))
    assert not schedule.in_window(job, dt.datetime(2026, 12, 18, 3, 0, tzinfo=gst))
    guard.kill("daily-report", "testing")
    assert "paused" in schedule.run("daily-report")["skipped"]


def test_run_records_job(tmp_path, monkeypatch):
    fake = tmp_path / "claude"
    fake.write_text("#!/bin/sh\necho fake claude ran \"$1\"\n")
    fake.chmod(0o755)
    monkeypatch.setenv("HH_CLAUDE_BIN", str(fake))
    r = schedule.run("daily-report", force=True)
    assert r["exit_code"] == 0
    assert "fake claude ran" in open(r["log"]).read()
    st = schedule.last_runs()
    assert any(j["job"] == "daily-report" and j["last_exit"] == 0 for j in st)


def test_mail_not_configured_is_clear():
    with pytest.raises(RuntimeError):
        mailer.send("a@b.com", "s", "b")
