"""The patcher app's helpers (no window, no ROMs needed)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kirapatch_ds import app  # noqa: E402


def fake_rom(tmp_path: Path, code: str, name: str = "game.nds") -> Path:
    data = bytearray(0x400)
    data[0x0C:0x10] = code.encode("ascii")
    path = tmp_path / name
    path.write_bytes(bytes(data))
    return path


def test_default_output_names() -> None:
    rom = Path("C:/roms/Pokemon - Diamond.nds")
    assert app.default_output(rom, 64).name == "Pokemon - Diamond [1 in 64].nds"
    assert app.default_output(rom, 1).name == "Pokemon - Diamond [always shiny].nds"
    assert app.default_output(rom, 64).parent == rom.parent


def test_odds_are_the_slider_stops() -> None:
    assert app.ODDS == tuple(2 ** k for k in range(13))


def test_inspect_unknown_dump_of_a_known_game(tmp_path: Path) -> None:
    item = app.inspect_rom(fake_rom(tmp_path, "ADAE"))
    assert not item["supported"]
    assert item["title"] == "Pokemon - Diamond"
    assert "hasn't been checked" in item["message"]


def test_inspect_unknown_heartgold_dump(tmp_path: Path) -> None:
    item = app.inspect_rom(fake_rom(tmp_path, "IPKE"))
    assert not item["supported"] and item["title"] == "Pokemon - HeartGold"
    assert "hasn't been checked" in item["message"]


def test_inspect_non_rom_and_missing_file(tmp_path: Path) -> None:
    tiny = tmp_path / "notes.txt"
    tiny.write_text("hello")
    assert app.inspect_rom(tiny)["message"] == "This doesn't look like a DS ROM."
    assert "Couldn't read" in app.inspect_rom(tmp_path / "missing.nds")["message"]


def test_api_exposes_only_methods(tmp_path: Path, monkeypatch) -> None:
    # pywebview walks every public attribute of js_api; a public window
    # attribute made it recurse through the whole native control tree.
    monkeypatch.setenv("APPDATA", str(tmp_path))
    api = app.Api([])
    public = [name for name in vars(api) if not name.startswith("_")]
    assert public == []


def test_patch_refuses_to_overwrite_the_rom(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path))
    rom = fake_rom(tmp_path, "ADAE")
    result = app.Api([])._patch(rom, 64, {"wild"}, rom)
    assert not result["ok"] and "never overwritten" in result["error"]
    assert rom.read_bytes()[0x0C:0x10] == b"ADAE"


def test_patch_refuses_unknown_dump(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path))
    out = tmp_path / "out.nds"
    result = app.Api([])._patch(fake_rom(tmp_path, "ADAE"), 64, {"wild"}, out)
    assert not result["ok"] and not out.exists()


def test_coverage_follows_each_game() -> None:
    from kirapatch_ds import diamond_wild as dw
    sinnoh, sinnoh_note = app.coverage(dw.DIAMOND_EU_REV5)
    johto, johto_note = app.coverage(dw.HEARTGOLD_EU)
    assert all(sinnoh.values())                                  # every switch applies to Diamond
    assert johto["radar"] is None and johto["honey"] is None     # no Poke Radar or honey trees in HG/SS
    assert all(johto[k] for k in ("wild", "legendaries", "gifts", "eggs"))
    assert set(sinnoh) == set(johto) == set(dw.CATEGORIES)
    assert "Red Gyarados" in johto_note and "Poke Radar" in sinnoh_note


def test_supported_list_names_every_game() -> None:
    names = " ".join(g["name"] for g in app.SUPPORTED)
    for game in ("Diamond", "Pearl", "Platinum", "HeartGold", "SoulSilver"):
        assert game in names
    assert all(g["on"] for g in app.SUPPORTED)


def test_bug_report_body_has_details_and_no_paths() -> None:
    body = app.bug_report_body({"game": "Pokemon - Diamond · Europe · Rev 5 · ADAE", "odds": 1,
                                "categories": ["wild", "eggs"], "message": "line one\nline two"})
    assert "**What happened?**" in body
    assert f"KiraPatch DS {app.__version__}" in body
    assert "- ROM: Pokemon - Diamond · Europe · Rev 5 · ADAE" in body
    assert "- Odds: always shiny" in body and "- Applies to: wild, eggs" in body
    assert "line one line two" in body
    empty = app.bug_report_body({})
    assert "- ROM: none loaded" in empty and "- Last message: -" in empty


def test_support_request_has_the_dump_details_and_no_paths() -> None:
    issue = app.support_request({"game": "Diamond", "code": "ADAF", "version": 0,
                                 "sha1": "a" * 40, "program": "b" * 40})
    assert issue["title"] == "Support: Pokemon Diamond (ADAF, version 0)"
    assert issue["labels"] == "dump support"
    body = issue["body"]
    assert "- Game code: ADAF" in body and "- SHA-1: " + "a" * 40 in body and "- Program fingerprint: " + "b" * 40 in body
    assert "\\" not in body and ".nds" not in body


def test_newer_release_compares_versions() -> None:
    release = {"tag_name": "v1.2.0", "html_url": "https://github.com/eightmouse/KiraPatch-DS/releases/tag/v1.2.0"}
    assert app.newer_release(release, "1.1.0") == {"version": "1.2.0", "url": release["html_url"]}
    assert app.newer_release(release, "1.2.0") is None
    assert app.newer_release(release, "1.10.0") is None
    assert app.newer_release({"tag_name": "v1.10.0", "html_url": "x"}, "1.9.0")["url"].endswith("/releases/latest")
    assert app.newer_release({**release, "prerelease": True}, "1.0.0") is None
    assert app.newer_release({"tag_name": "nightly"}, "1.0.0") is None
