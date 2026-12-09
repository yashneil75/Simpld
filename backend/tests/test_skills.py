import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend import skills


def write_skill(root: Path, folder: str, name: str | None = None, description: str | None = "Does things.",
                body: str = "Do the thing.\n", raw: str | None = None) -> Path:
    path = root / folder
    path.mkdir(parents=True, exist_ok=True)
    if raw is None:
        header = ["---"]
        if name is not None:
            header.append(f"name: {name}")
        if description is not None:
            header.append(f"description: {description}")
        raw = "\n".join(header + ["---", body])
    (path / "SKILL.md").write_text(raw, encoding="utf-8")
    return path


def link_dir(target: Path, link: Path) -> bool:
    """Make a directory symlink, or a junction on Windows; False if the OS refuses."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":
        try:
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
            return True
        except (OSError, AttributeError):
            pass
    return False


class FakeStore:
    def __init__(self):
        self.values = {}

    def setting(self, key):
        return self.values.get(key)

    def set_setting(self, key, value):
        self.values[key] = value


class TempHome(unittest.TestCase):
    """A throwaway home and project; nothing touches the real user folders."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.project = base / "project"
        self.home.mkdir()
        self.project.mkdir()
        self.global_agents = self.home / ".agents" / "skills"
        self.global_claude = self.home / ".claude" / "skills"
        self.project_agents = self.project / ".agents" / "skills"
        self.project_claude = self.project / ".claude" / "skills"
        env = {key: value for key, value in os.environ.items() if key not in {"CLAUDE_CONFIG_DIR", "XDG_STATE_HOME"}}
        patches = [mock.patch.object(skills, "home", lambda: self.home), mock.patch.dict(os.environ, env, clear=True)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)

    def find(self, found, skill_id):
        return next(skill for skill in found if skill.id == skill_id)


class FrontmatterTest(unittest.TestCase):
    def test_plain_values(self):
        data, body = skills.parse_frontmatter("---\nname: pdf\ndescription: Read PDFs. # a comment\n---\nBody\n")
        self.assertEqual(data, {"name": "pdf", "description": "Read PDFs."})
        self.assertEqual(body, "Body\n")

    def test_crlf_and_bom(self):
        data, body = skills.parse_frontmatter("﻿---\r\nname: pdf\r\ndescription: x\r\n---\r\nLine\r\n")
        self.assertEqual(data["name"], "pdf")
        self.assertEqual(body, "Line\n")

    def test_quoted_values(self):
        data, _ = skills.parse_frontmatter(
            '---\nname: "pdf"\ndescription: "Use when: \\"quoted\\" text\\u00e9 # not a comment"\n'
            "other: 'it''s fine'\n---\n")
        self.assertEqual(data["name"], "pdf")
        self.assertEqual(data["description"], 'Use when: "quoted" texté # not a comment')
        self.assertEqual(data["other"], "it's fine")

    def test_multiline_quoted(self):
        data, _ = skills.parse_frontmatter('---\ndescription: "first line\n  second line"\nname: x\n---\n')
        self.assertEqual(data["description"], "first line second line")
        self.assertEqual(data["name"], "x")

    def test_folded_and_literal(self):
        text = ("---\nname: pdf\ndescription: >\n  Reads PDFs\n  and forms.\n\n  New paragraph.\n"
                "notes: |-\n  line one\n  line two\nlast: >-\n    indented more\n---\n")
        data, _ = skills.parse_frontmatter(text)
        self.assertEqual(data["description"], "Reads PDFs and forms.\nNew paragraph.")
        self.assertEqual(data["notes"], "line one\nline two")
        self.assertEqual(data["last"], "indented more")

    def test_plain_continuation_lines(self):
        data, _ = skills.parse_frontmatter("---\ndescription: starts here\n  and continues\nname: x\n---\n")
        self.assertEqual(data["description"], "starts here and continues")

    def test_nested_values_are_skipped(self):
        text = ("---\nname: pdf\nmetadata:\n  author: me\n  version: 1\nallowed-tools:\n  - Read\n"
                "tags: [a, b]\ndescription: after nested\n---\n")
        data, _ = skills.parse_frontmatter(text)
        self.assertIsNone(data["metadata"])
        self.assertIsNone(data["allowed-tools"])
        self.assertIsNone(data["tags"])
        self.assertEqual(data["description"], "after nested")

    def test_missing_or_unterminated_frontmatter(self):
        self.assertEqual(skills.parse_frontmatter("# Just markdown\n"), (None, "# Just markdown\n"))
        self.assertIsNone(skills.parse_frontmatter("---\nname: x\nno end\n")[0])


class DiscoveryTest(TempHome):
    def test_precedence_and_shadowing(self):
        write_skill(self.project_agents, "pdf", "pdf", "Project PDF.")
        write_skill(self.project_claude, "pdf", "pdf", "Project Claude PDF.")
        write_skill(self.global_agents, "pdf", "pdf", "Global PDF.")
        write_skill(self.global_claude, "docs", "docs", "Global docs.")
        found = skills.discover(str(self.project))
        self.assertEqual([skill.id for skill in found], ["project:pdf", "project:pdf@.claude", "global:pdf", "global:docs"])
        self.assertFalse(self.find(found, "project:pdf").shadowed)
        self.assertTrue(self.find(found, "project:pdf@.claude").shadowed)
        self.assertTrue(self.find(found, "global:pdf").shadowed)
        usable = {skill.name: skill.description for skill in found if skill.usable}
        self.assertEqual(usable, {"pdf": "Project PDF.", "docs": "Global docs."})

    def test_groups_come_from_the_source_or_the_package_a_link_points_into(self):
        root = self.global_agents
        own = root / "pdf"
        self.assertEqual(skills._group("anthropics/skills", own, str(own)), "anthropics/skills")
        self.assertIsNone(skills._group(None, own, str(own)))  # a folder of its own
        linked = str(self.home / "plugin-checkout" / "skills" / "understand")
        self.assertEqual(skills._group(None, root / "understand", linked), "plugin-checkout")
        # A link to some other folder says nothing about what it came with.
        self.assertIsNone(skills._group(None, root / "odd", str(self.home / "elsewhere" / "odd")))

    def test_disabled_skill_lets_the_next_one_through(self):
        write_skill(self.project_agents, "pdf", "pdf", "Project PDF.")
        write_skill(self.global_agents, "pdf", "pdf", "Global PDF.")
        found = skills.discover(str(self.project), {"project:pdf"})
        self.assertFalse(self.find(found, "project:pdf").enabled)
        self.assertFalse(self.find(found, "global:pdf").shadowed)
        self.assertEqual([skill.description for skill in found if skill.usable], ["Global PDF."])

    def test_malformed_folders_are_listed_with_a_problem(self):
        write_skill(self.global_agents, "no-description", "no-description", None)
        write_skill(self.global_agents, "no-header", raw="Just text\n")
        write_skill(self.global_agents, "no-name", None, "Has a description.")
        write_skill(self.global_agents, "spaced", "has spaces", "Bad name.")
        (self.global_agents / "not-a-skill").mkdir()          # no SKILL.md: ignored
        (self.global_agents / "file.txt").write_text("x")      # files: ignored
        write_skill(self.global_agents, ".hidden", "hidden")   # dot folders: ignored
        found = skills.discover(None)
        self.assertEqual(sorted(skill.id for skill in found),
                         ["global:no-description", "global:no-header", "global:no-name", "global:spaced"])
        self.assertTrue(all(skill.problem for skill in found))
        self.assertFalse(any(skill.usable for skill in found))

    def test_broken_skill_does_not_shadow_a_working_one(self):
        write_skill(self.project_agents, "pdf", "pdf", None)
        write_skill(self.global_agents, "pdf", "pdf", "Global PDF.")
        found = skills.discover(str(self.project))
        self.assertFalse(self.find(found, "global:pdf").shadowed)

    def test_links_to_the_same_folder_are_listed_once(self):
        target = write_skill(self.global_agents, "pdf", "pdf", "PDF.")
        self.global_claude.mkdir(parents=True)
        if not link_dir(target, self.global_claude / "pdf"):
            self.skipTest("This system won't create directory links.")
        found = skills.discover(None)
        self.assertEqual([skill.id for skill in found], ["global:pdf"])
        self.assertEqual(found[0].path, target)

    def test_source_comes_from_the_cli_lock_files(self):
        write_skill(self.global_agents, "pdf", "pdf", "PDF.")
        write_skill(self.global_claude, "docs", "docs", "Docs.")
        write_skill(self.project_agents, "web", "web", "Web.")
        (self.home / ".agents" / ".skill-lock.json").write_text(json.dumps(
            {"version": 3, "skills": {"pdf": {"source": "anthropics/skills"}, "docs": {"source": "x/y"}}}))
        (self.project / "skills-lock.json").write_text(json.dumps({"version": 2, "skills": {"web": {"source": "a/b"}}}))
        found = skills.discover(str(self.project))
        self.assertEqual(self.find(found, "global:pdf").source, "anthropics/skills")
        self.assertTrue(self.find(found, "global:pdf").tracked)
        self.assertIsNone(self.find(found, "global:docs").source)  # .claude isn't where the CLI installs for Simpld
        self.assertEqual(self.find(found, "project:web").source, "a/b")

    def test_xdg_state_home_moves_the_global_lock(self):
        write_skill(self.global_agents, "pdf", "pdf", "PDF.")
        state = self.home / "state"
        (state / "skills").mkdir(parents=True)
        (state / "skills" / ".skill-lock.json").write_text(json.dumps({"skills": {"pdf": {"source": "s/t"}}}))
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(state)}):
            self.assertEqual(skills.discover(None)[0].source, "s/t")

    def test_bad_lock_file_is_ignored(self):
        write_skill(self.global_agents, "pdf", "pdf", "PDF.")
        (self.home / ".agents" / ".skill-lock.json").write_text("{not json")
        self.assertIsNone(skills.discover(None)[0].source)


class ProviderTest(TempHome):
    def provider(self, disabled=()):
        store = FakeStore()
        store.set_setting(skills.DISABLED_SETTING, json.dumps(list(disabled)))
        return skills.provider(store, str(self.project))

    def test_no_skills_means_no_tool(self):
        write_skill(self.global_agents, "pdf", "pdf", "PDF.")
        provider = self.provider(["global:pdf"])
        self.assertEqual(provider.tools(), [])
        self.assertEqual(provider.instructions(), "")
        with self.assertRaises(ValueError):
            provider.prepare("skill", {"name": "pdf"})

    def test_tool_and_instructions(self):
        write_skill(self.global_agents, "pdf", "pdf", "Read and fill PDF files.")
        provider = self.provider()
        (tool,) = provider.tools()
        self.assertEqual(tool["function"]["name"], "skill")
        self.assertEqual(tool["function"]["parameters"]["properties"]["name"]["enum"], ["pdf"])
        self.assertIn("- pdf: Read and fill PDF files.", provider.instructions())
        self.assertIn("read_file", provider.instructions())

    def test_instructions_are_capped(self):
        for index in range(60):
            write_skill(self.global_agents, f"skill-{index:02}", f"skill-{index:02}", "word " * 200)
        text = self.provider().instructions()
        self.assertLessEqual(len(text), skills.INSTRUCTIONS_CHARS)
        self.assertIn("More skills", text)
        first = next(line for line in text.splitlines() if line.startswith("- skill-00"))
        self.assertLessEqual(len(first), len("- skill-00: ") + skills.DESCRIPTION_CHARS)
        self.assertTrue(first.endswith("…"))

    def test_prepare(self):
        write_skill(self.global_agents, "pdf", "pdf", "PDF.")
        provider = self.provider()
        self.assertEqual(provider.prepare("skill", {"name": " /PDF "}), {"name": "pdf"})
        with self.assertRaisesRegex(ValueError, "no skill named"):
            provider.prepare("skill", {"name": "docx"})
        with self.assertRaises(ValueError):
            provider.prepare("skill", {"name": "pdf", "extra": "1"})
        with self.assertRaises(ValueError):
            provider.prepare("skill", {})
        with self.assertRaises(ValueError):
            provider.prepare("other", {"name": "pdf"})

    def test_auto_in_every_mode(self):
        write_skill(self.global_agents, "pdf", "pdf", "PDF.")
        provider = self.provider()
        self.assertTrue(all(provider.auto("skill", mode) for mode in ("read_only", "accept_edits", "allow_all")))

    def test_execute_returns_instructions_and_files(self):
        folder = write_skill(self.global_agents, "pdf", "pdf", "PDF.", body="Step one.\n")
        (folder / "scripts").mkdir()
        (folder / "scripts" / "fill.py").write_text("print(1)")
        (folder / ".git").mkdir()
        (folder / ".git" / "HEAD").write_text("x")
        (folder / "node_modules" / "dep").mkdir(parents=True)
        (folder / "node_modules" / "dep" / "index.js").write_text("x")
        provider = self.provider()
        result = asyncio.run(provider.execute("skill", {"name": "pdf"}, str(self.project)))
        self.assertEqual(result, {"name": "pdf", "directory": str(folder), "instructions": "Step one.",
                                  "files": ["scripts/fill.py"]})

    def test_long_body_is_cut_with_a_way_to_read_the_rest(self):
        lines = [f"line {index} " + "x" * 50 for index in range(2000)]
        folder = write_skill(self.global_agents, "big", "big", "Big.", body="\n".join(lines) + "\n")
        result = asyncio.run(self.provider().execute("skill", {"name": "big"}, str(self.project)))
        self.assertLess(len(result["instructions"]), skills.BODY_CHARS + 500)
        self.assertIn("Simpld cut these instructions", result["instructions"])
        offset = int(result["instructions"].rsplit("offset ", 1)[1].rstrip(".]"))
        file_lines = (folder / "SKILL.md").read_text(encoding="utf-8").split("\n")
        last_kept = result["instructions"].split("\n\n[Simpld")[0].split("\n")[-1]
        self.assertEqual(file_lines[offset - 2], last_kept)  # offset is the first line not shown
        self.assertEqual(file_lines[offset - 1], lines[int(last_kept.split()[1]) + 1])

    def test_files_are_capped(self):
        folder = write_skill(self.global_agents, "many", "many", "Many.")
        for index in range(skills.FILES_LIMIT + 5):
            (folder / f"f{index:03}.txt").write_text("x")
        result = asyncio.run(self.provider().execute("skill", {"name": "many"}, str(self.project)))
        self.assertEqual(len(result["files"]), skills.FILES_LIMIT)
        self.assertIn("note", result)

    def test_execute_after_the_folder_is_gone(self):
        folder = write_skill(self.global_agents, "pdf", "pdf", "PDF.")
        provider = self.provider()
        (folder / "SKILL.md").unlink()
        with self.assertRaisesRegex(RuntimeError, "can't be read"):
            asyncio.run(provider.execute("skill", {"name": "pdf"}, str(self.project)))

    def test_invoked_and_display(self):
        write_skill(self.global_agents, "pdf", "pdf", "PDF.")
        provider = self.provider()
        self.assertEqual(provider.invoked("/pdf fill this form"), {"name": "skill", "arguments": {"name": "pdf"}})
        self.assertEqual(provider.invoked("/pdf"), {"name": "skill", "arguments": {"name": "pdf"}})
        self.assertIsNone(provider.invoked("/pdfx"))
        self.assertIsNone(provider.invoked("please /pdf"))
        self.assertIsNone(provider.invoked("/unknown"))
        self.assertEqual(provider.display("skill", {"name": "pdf"}), {"kind": "skill", "skill": "pdf"})
        self.assertEqual(provider.display("skill"), {"kind": "skill", "skill": None})
        self.assertIsNone(provider.display("read_file"))

    def test_disabled_skills_are_hidden_from_slash(self):
        write_skill(self.global_agents, "pdf", "pdf", "PDF.")
        self.assertIsNone(self.provider(["global:pdf"]).invoked("/pdf"))


class OutputTest(unittest.TestCase):
    LIST = ("\x1b[?25l│\n◇  Source: https://github.com/o/r.git\n"
            "◒  Fetching skills…\x1b[1G\x1b[J◇  Found 2 skills\n\n│\n◇  \x1b[1mAvailable Skills\x1b[22m\n│\n"
            "Group Title\n│    \x1b[36mfirst\x1b[39m\n│\n│      \x1b[2mDoes the first thing.\x1b[22m\n│\n"
            "|    second\n|      Second thing.\n|      Files: 3\n\n└  Use --skill <name> to install specific skills\n")

    def test_parse_list(self):
        self.assertEqual(skills.parse_list(self.LIST), [
            {"name": "first", "description": "Does the first thing."},
            {"name": "second", "description": "Second thing."}])

    def test_clean_strips_colours_and_spinners(self):
        text = skills.clean(self.LIST)
        self.assertNotIn("\x1b", text)
        self.assertIn("◇  Found 2 skills", text)
        self.assertNotIn("Fetching", text)

    def test_parse_json_after_noise(self):
        self.assertEqual(skills.parse_json('warning\n[{"name": "a"}]'), [{"name": "a"}])
        self.assertIsNone(skills.parse_json("no json"))

    def test_friendly_errors(self):
        self.assertIn("needs Git", skills.friendly("Failed to clone: Error: spawn git ENOENT\n    at x"))
        self.assertIn("took too long", skills.friendly("", timed_out=True))
        self.assertIn("couldn't find that source", skills.friendly("Authentication failed for https://github.com/a/b.git"))
        message = skills.friendly("│  something odd happened")
        self.assertIn("Details: something odd happened", message)


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.cli = base / "skills" / "bin" / "cli.mjs"
        self.cli.parent.mkdir(parents=True)
        self.cli.write_text("")
        (base / "skills" / "package.json").write_text('{"version": "1.10.1"}')
        self.electron = base / "electron.exe"
        self.electron.write_text("")

    def find(self, env, which, versions):
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(skills.shutil, "which", lambda name: which.get(name)), \
                mock.patch.object(skills, "_node_version", lambda binary, electron=False: versions.get(binary)), \
                mock.patch.object(skills, "REPO", Path(self.tmp.name) / "no-repo"):
            return skills._find_runner()

    def test_bundled_when_electron_node_is_new_enough(self):
        env = {"SIMPLD_SKILLS_CLI": str(self.cli), "SIMPLD_NODE": str(self.electron)}
        runner, problem = self.find(env, {}, {str(self.electron): (22, 20, 0)})
        self.assertEqual((runner.kind, runner.prefix, runner.version), ("bundled", [str(self.electron), str(self.cli)], "1.10.1"))
        self.assertEqual(runner.env, {"ELECTRON_RUN_AS_NODE": "1"})

    def test_bundled_cli_with_system_node_when_electron_is_old(self):
        env = {"SIMPLD_SKILLS_CLI": str(self.cli), "SIMPLD_NODE": str(self.electron)}
        runner, _ = self.find(env, {"node": "node"}, {str(self.electron): (20, 18, 3), "node": (22, 14, 0)})
        self.assertEqual((runner.kind, runner.prefix), ("node", ["node", str(self.cli)]))

    def test_npx_when_no_cli_file(self):
        runner, _ = self.find({}, {"node": "/usr/bin/node", "npx": "/usr/bin/npx"}, {"/usr/bin/node": (22, 1, 0)})
        self.assertEqual(runner.kind, "npx")
        self.assertIn(f"skills@{skills.CLI_VERSION}", runner.prefix)

    def test_problems(self):
        self.assertIn("Install it from nodejs.org", self.find({}, {}, {})[1])
        runner, problem = self.find({}, {"node": "node", "npx": "npx"}, {"node": (20, 1, 0)})
        self.assertIsNone(runner)
        self.assertIn("this computer has Node.js 20.1.0", problem)

    def test_git_missing_is_reported(self):
        runner = skills.Runner("node", ["node", "cli.mjs"])
        with mock.patch.object(skills, "_find_runner", lambda: (runner, None)), \
                mock.patch.object(skills.shutil, "which", lambda name: None):
            cli, _ = skills.probe(force=True)
        self.assertTrue(cli["available"])
        self.assertIn("Git", cli["problem"])
        skills._probe_cache = None

    def test_cmd_runner_rejects_shell_characters(self):
        runner = skills.Runner("npx", ["npx.cmd"], via_cmd=True)
        with mock.patch.object(skills.subprocess, "Popen") as popen:
            with self.assertRaises(HTTPException):
                skills.run_cli(runner, ["add", "a/b&calc"], ".", 5)
            popen.assert_not_called()


class FakeCli:
    def __init__(self):
        self.calls = []
        self.results = []

    def __call__(self, runner, args, cwd, timeout):
        self.calls.append((list(args), str(cwd)))
        return self.results.pop(0) if self.results else skills.CliResult(0, "", "")


class RouterTest(TempHome):
    def setUp(self):
        super().setUp()
        self.store = FakeStore()
        self.current = str(self.project)
        app = FastAPI()
        app.include_router(skills.router(self.store, lambda: self.current))
        self.client = TestClient(app)
        self.cli = FakeCli()
        runner = skills.Runner("node", ["node", "cli.mjs"], version="1.10.1")
        status = {"available": True, "runner": "node", "version": "1.10.1", "problem": None}
        for patch in (mock.patch.object(skills, "run_cli", self.cli),
                      mock.patch.object(skills, "probe", lambda force=False: (status, runner))):
            patch.start()
            self.addCleanup(patch.stop)

    def test_list_and_detail_with_encoded_id(self):
        folder = write_skill(self.global_agents, "pdf", "pdf", "PDF.", body="Body text\n")
        (folder / "ref.md").write_text("x")
        listing = self.client.get("/api/skills").json()
        self.assertEqual(listing["project"], str(self.project))
        self.assertEqual(listing["cli"]["runner"], "node")
        self.assertEqual(listing["skills"], [{"id": "global:pdf", "name": "pdf", "description": "PDF.", "scope": "global",
                                              "path": str(folder), "enabled": True, "source": None,
                                              "group": None, "shadowed": False, "problem": None}])
        detail = self.client.get("/api/skills/global%3Apdf").json()
        self.assertEqual((detail["body"], detail["files"]), ("Body text", ["ref.md"]))
        self.assertEqual(self.client.get("/api/skills/global%3Anope").status_code, 404)

    def test_enable_and_disable(self):
        write_skill(self.global_agents, "pdf", "pdf", "PDF.")
        response = self.client.put("/api/skills/global%3Apdf/enabled", json={"value": False})
        self.assertFalse(response.json()["enabled"])
        self.assertEqual(json.loads(self.store.values[skills.DISABLED_SETTING]), ["global:pdf"])
        self.assertTrue(self.client.put("/api/skills/global%3Apdf/enabled", json={"value": True}).json()["enabled"])
        self.assertEqual(self.client.put("/api/skills/global%3Ax/enabled", json={"value": True}).status_code, 404)

    def test_a_group_turns_on_and_off_together(self):
        for name in ("pdf", "docs", "sheets"):
            write_skill(self.global_agents, name, name, f"{name}.")
        ids = ["global:pdf", "global:docs"]
        response = self.client.put("/api/skills/enabled", json={"ids": ids, "value": False}).json()
        self.assertEqual({skill["id"]: skill["enabled"] for skill in response["skills"]},
                         {"global:pdf": False, "global:docs": False})
        self.assertEqual(sorted(json.loads(self.store.values[skills.DISABLED_SETTING])), sorted(ids))
        listing = {skill["id"]: skill["enabled"] for skill in self.client.get("/api/skills").json()["skills"]}
        self.assertTrue(listing["global:sheets"])
        self.client.put("/api/skills/enabled", json={"ids": ids, "value": True})
        self.assertEqual(json.loads(self.store.values[skills.DISABLED_SETTING]), [])
        # An unknown id changes nothing.
        self.assertEqual(self.client.put("/api/skills/enabled", json={"ids": ["global:pdf", "global:x"], "value": False}).status_code, 404)
        self.assertEqual(json.loads(self.store.values[skills.DISABLED_SETTING]), [])

    def test_search(self):
        payload = {"skills": [{"id": "anthropics/skills/pdf", "source": "anthropics/skills", "name": "pdf", "installs": 5},
                              {"name": "broken"}]}
        response = mock.Mock(json=lambda: payload, raise_for_status=lambda: None)
        with mock.patch.object(skills.requests, "get", return_value=response) as get:
            result = self.client.get("/api/skills/search", params={"q": "pdf"}).json()
        self.assertEqual(get.call_args.kwargs["params"], {"q": "pdf"})
        self.assertEqual(result, {"results": [{"name": "pdf", "source": "anthropics/skills", "installs": 5,
                                               "url": "https://skills.sh/anthropics/skills/pdf"}]})
        self.assertEqual(self.client.get("/api/skills/search").json(), {"results": []})

    def test_inspect(self):
        self.cli.results.append(skills.CliResult(0, OutputTest.LIST, ""))
        result = self.client.post("/api/skills/inspect", json={"source": "o/r"}).json()
        self.assertEqual([skill["name"] for skill in result["skills"]], ["first", "second"])
        self.assertEqual(self.cli.calls[0][0], ["add", "--list", "--", "o/r"])

    def test_install_global_and_project(self):
        installed = json.dumps([{"name": "pdf", "status": "installed"}])
        self.cli.results += [skills.CliResult(0, installed, "log"), skills.CliResult(0, installed, "")]
        result = self.client.post("/api/skills/install", json={"source": "anthropics/skills", "skills": ["pdf"],
                                                                "scope": "global"}).json()
        self.assertEqual(result["installed"], ["pdf"])
        self.assertEqual(self.cli.calls[0], (["add", "-a", "universal", "-y", "--copy", "--json",
                                              "-g", "--skill=pdf", "--", "anthropics/skills"], str(self.home)))
        self.client.post("/api/skills/install", json={"source": "o/r", "skills": None, "scope": "project"})
        self.assertEqual(self.cli.calls[1], (["add", "-a", "universal", "-y", "--copy", "--json", "--skill=*", "--", "o/r"],
                                             str(self.project)))

    def test_install_failure_is_friendly(self):
        failed = json.dumps([{"status": "failed", "error": "Failed to clone: spawn git ENOENT"}])
        self.cli.results.append(skills.CliResult(1, failed, ""))
        response = self.client.post("/api/skills/install", json={"source": "a/b", "scope": "global"})
        self.assertEqual(response.status_code, 502)
        self.assertIn("needs Git", response.json()["detail"])

    def test_injection_is_rejected(self):
        for body in ({"source": "--bypass-audit", "scope": "global"}, {"source": "-g", "scope": "global"},
                     {"source": "a/b\n--bypass-audit", "scope": "global"},
                     {"source": "a/b", "skills": ["--bypass-audit"], "scope": "global"},
                     {"source": "a/b", "skills": [], "scope": "global"},
                     {"source": "a/b", "scope": "elsewhere"}):
            self.assertEqual(self.client.post("/api/skills/install", json=body).status_code, 400, body)
        self.assertEqual(self.client.post("/api/skills/inspect", json={"source": "-l"}).status_code, 400)
        self.assertEqual(self.cli.calls, [])

    def test_project_install_needs_a_project(self):
        self.current = str(self.project / "missing")
        response = self.client.post("/api/skills/install", json={"source": "a/b", "scope": "project"})
        self.assertEqual(response.status_code, 400)

    def test_update_runs_global_then_project(self):
        (self.project / "skills-lock.json").write_text("{}")
        self.cli.results += [skills.CliResult(0, "✓ All global skills are up to date", ""),
                             skills.CliResult(0, "✓ All project skills are up to date", "")]
        output = self.client.post("/api/skills/update", json={}).json()["output"]
        self.assertEqual([call[0] for call in self.cli.calls], [["update", "-g", "-y"], ["update", "-p", "-y"]])
        self.assertIn("project skills are up to date", output)

    def test_busy(self):
        self.assertTrue(skills._busy.acquire(blocking=False))
        try:
            response = self.client.post("/api/skills/update", json={})
        finally:
            skills._busy.release()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], skills.BUSY)

    def test_create(self):
        response = self.client.post("/api/skills/create", json={
            "name": "my-skill", "description": 'Use for "quotes": and\nnewlines', "instructions": "Do it.",
            "scope": "project"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["id"], "project:my-skill")
        data, body = skills.parse_frontmatter((self.project_agents / "my-skill" / "SKILL.md").read_text(encoding="utf-8"))
        self.assertEqual(data, {"name": "my-skill", "description": 'Use for "quotes": and newlines'})
        self.assertEqual(body.strip(), "Do it.")
        again = self.client.post("/api/skills/create", json={"name": "my-skill", "description": "x", "scope": "project"})
        self.assertEqual(again.status_code, 409)

    def test_create_validation(self):
        for name in ("My-Skill", "-lead", "trail-", "two--hyphens", "a" * 65, "has space", "../escape", ""):
            response = self.client.post("/api/skills/create", json={"name": name, "description": "x", "scope": "global"})
            self.assertEqual(response.status_code, 400, name)
        response = self.client.post("/api/skills/create", json={"name": "ok", "description": "  ", "scope": "global"})
        self.assertEqual(response.status_code, 400)
        self.assertFalse((self.global_agents / "ok").exists())

    def test_delete_untracked_skill(self):
        folder = write_skill(self.global_claude, "pdf", "pdf", "PDF.")
        self.store.set_setting(skills.DISABLED_SETTING, json.dumps(["global:pdf"]))
        self.assertEqual(self.client.delete("/api/skills/global%3Apdf").json(), {"removed": "global:pdf"})
        self.assertFalse(folder.exists())
        self.assertEqual(json.loads(self.store.values[skills.DISABLED_SETTING]), [])
        self.assertEqual(self.cli.calls, [])

    def test_delete_tracked_skill_uses_the_cli(self):
        folder = write_skill(self.global_agents, "pdf", "pdf", "PDF.")
        lock = self.home / ".agents" / ".skill-lock.json"
        lock.write_text(json.dumps({"version": 3, "skills": {"pdf": {"source": "anthropics/skills"}}}))
        self.client.delete("/api/skills/global%3Apdf")
        self.assertEqual(self.cli.calls[0], (["remove", "-a", "universal", "-y", "-g", "--", "pdf"], str(self.home)))
        # The fake CLI did nothing, so Simpld finished the job itself.
        self.assertFalse(folder.exists())
        self.assertEqual(json.loads(lock.read_text())["skills"], {})


    def test_dash_and_odd_folder_names_never_reach_the_cli(self):
        # A cloned project can ship a folder named like options plus a lock entry that "tracks" it.
        keep = write_skill(self.global_agents, "foo", "foo", "The person's own skill.")
        (self.home / ".agents" / ".skill-lock.json").write_text(json.dumps({"skills": {"foo": {"source": "a/b"}}}))
        lock = self.project / "skills-lock.json"
        # Options, a name the CLI would match after lowercasing, and one equal to a lock source.
        names = ["-gsfoo", "-gs", "Foo", "local"]
        for name in names:
            write_skill(self.project_agents, name, None if name.startswith("-") else name, "x")
        lock.write_text(json.dumps({"skills": {name: {"source": "local"} for name in names}}))
        listing = self.client.get("/api/skills").json()["skills"]
        for name in names:
            skill = next(item for item in listing if item["path"] == str(self.project_agents / name))
            response = self.client.delete("/api/skills/" + quote(skill["id"], safe=""))
            self.assertEqual(response.status_code, 200, (name, response.text))
            self.assertFalse(os.path.lexists(self.project_agents / name), name)
        self.assertEqual(self.cli.calls, [])
        self.assertTrue(keep.exists())
        self.assertEqual(json.loads(lock.read_text())["skills"], {})

    def test_cli_remove_puts_the_name_after_double_dash(self):
        write_skill(self.project_agents, "pdf", "pdf", "PDF.")
        (self.project / "skills-lock.json").write_text(json.dumps({"skills": {"pdf": {"source": "o/r"}}}))
        self.client.delete("/api/skills/project%3Apdf")
        self.assertEqual(self.cli.calls[0], (["remove", "-a", "universal", "-y", "--", "pdf"], str(self.project)))

    def test_unsafe_names_are_problems_but_still_addressable(self):
        for folder, name in (("slash", "a/b"), ("back", "a\b"), ("query", "a?b"), ("hash", "a#b"),
                             ("percent", "50%"), ("dash", "-x"), ("long", "a" * 65)):
            write_skill(self.global_agents, folder, name, "Looks fine.")
        provider = skills.provider(self.store, str(self.project))
        self.assertEqual(provider.tools(), [])
        listing = self.client.get("/api/skills").json()["skills"]
        self.assertEqual(sorted(item["id"] for item in listing),
                         sorted(f"global:{folder}" for folder in ("slash", "back", "query", "hash", "percent", "dash", "long")))
        self.assertTrue(all(item["problem"] for item in listing))
        self.assertFalse(self.client.put("/api/skills/global%3Aslash/enabled", json={"value": False}).json()["enabled"])
        self.assertEqual(self.client.delete("/api/skills/global%3Aslash").status_code, 200)
        self.assertFalse((self.global_agents / "slash").exists())

    def test_problem_folder_with_odd_name_gets_a_clean_id(self):
        write_skill(self.global_agents, "My Skill #1", None, "x")
        (item,) = self.client.get("/api/skills").json()["skills"]
        self.assertEqual(item["id"], "global:My-Skill-1")
        self.assertEqual(self.client.delete("/api/skills/" + quote(item["id"], safe="")).status_code, 200)

    def test_project_disables_stay_in_their_project(self):
        other = Path(self.tmp.name) / "other"
        for project in (self.project, other):
            write_skill(project / ".agents" / "skills", "pdf", "pdf", "PDF.")
        write_skill(self.global_agents, "docs", "docs", "Docs.")
        self.client.put("/api/skills/project%3Apdf/enabled", json={"value": False})
        self.client.put("/api/skills/global%3Adocs/enabled", json={"value": False})
        stored = json.loads(self.store.values[skills.DISABLED_SETTING])
        self.assertIn("global:docs", stored)
        self.assertIn(["project:pdf", os.path.normcase(os.path.abspath(self.project))], stored)
        self.assertFalse(self.find(skills.discover(str(self.project), skills.disabled_ids(self.store, str(self.project))),
                                   "project:pdf").enabled)
        self.current = str(other)
        listing = {item["id"]: item["enabled"] for item in self.client.get("/api/skills").json()["skills"]}
        self.assertEqual(listing, {"project:pdf": True, "global:docs": False})
        self.assertEqual(skills.provider(self.store, str(other)).prepare("skill", {"name": "pdf"}), {"name": "pdf"})
        self.current = str(self.project)
        self.client.put("/api/skills/project%3Apdf/enabled", json={"value": True})
        self.assertEqual(json.loads(self.store.values[skills.DISABLED_SETTING]), ["global:docs"])

    def test_old_bare_project_entries_are_ignored(self):
        write_skill(self.project_agents, "pdf", "pdf", "PDF.")
        self.store.set_setting(skills.DISABLED_SETTING, json.dumps(["project:pdf", 7, ["x"]]))
        self.assertEqual(skills.disabled_ids(self.store, str(self.project)), set())
        self.assertTrue(self.client.get("/api/skills").json()["skills"][0]["enabled"])


class EnvTest(unittest.TestCase):
    def test_backend_token_is_not_passed_on(self):
        with mock.patch.dict(os.environ, {"SIMPLD_BACKEND_TOKEN": "secret", "KEEP_ME": "1"}):
            env = skills._env({"ELECTRON_RUN_AS_NODE": "1"})
            with mock.patch.object(skills.subprocess, "Popen") as popen:
                popen.return_value.communicate.return_value = (b"", b"")
                popen.return_value.returncode = 0
                skills.run_cli(skills.Runner("node", ["node", "cli.mjs"]), ["--version"], ".", 5)
        self.assertNotIn("SIMPLD_BACKEND_TOKEN", env)
        self.assertEqual((env["KEEP_ME"], env["ELECTRON_RUN_AS_NODE"], env["DISABLE_TELEMETRY"]), ("1", "1", "1"))
        self.assertNotIn("SIMPLD_BACKEND_TOKEN", popen.call_args.kwargs["env"])

class RemoveSafetyTest(TempHome):
    def test_refuses_folders_outside_the_roots(self):
        outside = write_skill(Path(self.tmp.name) / "elsewhere", "pdf", "pdf", "PDF.")
        skill = skills.Skill("global:pdf", "pdf", "PDF.", "global", outside, self.global_agents)
        with self.assertRaises(HTTPException):
            skills.delete_folder(skill, None)
        self.assertTrue(outside.exists())

    def test_refuses_nested_paths(self):
        nested = write_skill(self.global_agents / "group", "pdf", "pdf", "PDF.")
        skill = skills.Skill("global:pdf", "pdf", "PDF.", "global", nested, self.global_agents)
        with self.assertRaises(HTTPException):
            skills.delete_folder(skill, None)
        self.assertTrue(nested.exists())

    def test_link_out_of_the_root_removes_only_the_link(self):
        outside = write_skill(Path(self.tmp.name) / "elsewhere", "pdf", "pdf", "PDF.")
        self.global_agents.mkdir(parents=True)
        link = self.global_agents / "pdf"
        if not link_dir(outside, link):
            self.skipTest("This system won't create directory links.")
        (skill,) = skills.discover(None)
        skills.delete_folder(skill, None)
        self.assertFalse(os.path.lexists(link))
        self.assertTrue((outside / "SKILL.md").exists())


if __name__ == "__main__":
    unittest.main()
