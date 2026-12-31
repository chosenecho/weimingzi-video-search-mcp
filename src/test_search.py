import hashlib
import json
import sqlite3
import tarfile
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from build_index import build, grams, readonly
from install import restore
from search import excerpt, search_videos, get_context
from server import QuestionBudget, handle


class BaselineInstall(unittest.TestCase):
    def test_checksum_and_archive_paths(self):
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            for name in ["data/polished/group/test.md", "data/../escape.md", "data/other.db"]:
                archive = root / "test.tar.gz"
                with tarfile.open(archive, "w:gz") as tar:
                    member = tarfile.TarInfo(name)
                    member.size = 3
                    tar.addfile(member, BytesIO(b"abc"))
                with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                    restore(archive, root, "0" * 64)
                digest = hashlib.sha256(archive.read_bytes()).hexdigest()
                if name.endswith("test.md"):
                    restore(archive, root, digest)
                    self.assertEqual((root / name).read_bytes(), b"abc")
                else:
                    with self.assertRaisesRegex(ValueError, "Unexpected archive"):
                        restore(archive, root, digest)


class VideoSearch(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.idx = self.root / "test.db"
        (self.root / "data/db").mkdir(parents=True)
        src = sqlite3.connect(self.root / "data/db/polished.db")
        src.execute("""CREATE TABLE polished_documents(video_id, source_group, title,
                     upload_date, source_url, status, polished_md_path, output_sha256)""")
        for i, (vid, text) in enumerate([
            ("fake_p1", "一面墙\n\n松树和雪花\n\n山谷"),
            ("fake_p2", "松树\n\n雪花"),
            ("yt", "雪花和星空\n\nABxBC星空"),
        ], 1):
            group = "yt_wujixuanshi" if i == 3 else "bili_23191782"
            path = f"data/polished/{group}/{vid}.md"
            file = self.root / path
            file.parent.mkdir(parents=True, exist_ok=True)
            raw = ("# 同名\n\n" + text).replace("\n", "\r\n").encode()
            file.write_bytes(raw)
            src.execute("INSERT INTO polished_documents VALUES(?,?,?,?,?,?,?,?)",
                        (vid, group, "同名", f"2020-01-0{i}", "https://example.org/"+vid,
                         "completed_with_failures" if i == 3 else "completed", path,
                         hashlib.sha256(raw).hexdigest()))
        src.commit()
        src.close()
        self.assertEqual(build(self.root, self.idx), (3, 7))
        self.db = readonly(self.idx)
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row

    def test_global_cap_keeps_total_and_scoped_limit(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        self.db.backup(db)
        db.row_factory = sqlite3.Row
        for i in range(7):
            vid = f"extra{i}"
            db.execute("INSERT INTO videos(video_id,title) VALUES(?,?)", (vid, "测试"))
            db.executemany("INSERT INTO passages VALUES(?,?,?)",
                           [(vid, n, "海") for n in range(1, 12)])
        data = search_videos(db, ["海"], limit=10)
        self.assertEqual((data["total"], len(data["results"])), (7, 5))
        self.assertEqual(data["next_offset"], 5)
        tail = search_videos(db, ["海"], offset=data["next_offset"])
        self.assertNotIn("next_offset", tail)
        ids = [r["video_id"] for r in data["results"] + tail["results"]]
        self.assertEqual(len(set(ids)), 7)
        self.assertEqual(ids, sorted(ids, reverse=True))
        self.assertEqual(search_videos(db, ["海"], offset=7), {"total": 7, "results": []})
        self.assertEqual(search_videos(db, ["海"], limit=2)["results"], data["results"][:2])
        scoped = search_videos(db, ["海"], limit=10, video_id="extra0")
        self.assertEqual(len(scoped["results"][0]["matches"]), 10)
        self.assertNotIn("next_offset", scoped)

    def test_paging_rpc_and_filters(self):
        args = dict(keywords=["雪花"], limit=1, date_from="2020-01-02")
        req = dict(jsonrpc="2.0", id=1, method="tools/call",
                   params=dict(name="search_videos", arguments=args))
        def page():
            return json.loads(handle(self.db, req)["result"]["content"][0]["text"])
        first = page()
        self.assertEqual((first["next_offset"], first["total"]), (1, 2))
        self.assertIn("翻页", first["hint"])
        args["offset"] = first["next_offset"]
        last = page()
        self.assertNotIn("next_offset", last)
        self.assertNotIn("翻页", last["hint"])
        self.assertEqual({p["results"][0]["video_id"] for p in (first,last)}, {"fake_p2","yt"})
        args["offset"] = 2
        self.assertIn("已无", page()["hint"])
        for invalid in (-1, True, 1.2, "1", None):
            args["offset"] = invalid
            self.assertTrue(handle(self.db, req)["result"]["isError"])
        args.update(offset=1, video_id="yt")
        self.assertTrue(handle(self.db, req)["result"]["isError"])

    def test_budget_preserves_full_center_and_contiguous_neighbors(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        self.db.backup(db)
        db.row_factory = sqlite3.Row
        bodies = ["甲", "乙"*801, "丙"*400, "丁"*800, "戊"*1500]
        db.executemany("INSERT INTO passages VALUES('yt',?,?)", enumerate(bodies, 3))
        ctx = get_context(db, "yt", 5)
        self.assertTrue(ctx["truncated"])
        self.assertEqual([p["paragraph"] for p in ctx["paragraphs"]], [5, 6])
        self.assertEqual([p["text"] for p in ctx["paragraphs"]], bodies[2:4])
        self.assertNotIn("truncated", get_context(db, "yt", 5, 0, 1))
        self.assertEqual(get_context(db, "yt", 7)["paragraphs"],
                         [{"paragraph": 7, "text": bodies[-1]}])

    def test_preview_budget_and_full_context(self):
        # The same hit covers 2/4, 2/3 or 2/2 distinct terms.
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        self.db.backup(db)
        db.row_factory = sqlite3.Row
        body = "前" * 160 + "松树和雪花" + "后" * 160
        db.execute("UPDATE passages SET text=? WHERE video_id='fake_p1' AND paragraph=2", (body,))
        for extra, length in [(["风", "雾"], 48), (["风", "风"], 140), ([], 140)]:
            hits = search_videos(db, ["松树", "雪花", *extra])["results"]
            hit = hits[0]["matches"][0]
            self.assertEqual(len(hit["text"]), length)
            self.assertIn("松树和雪花", hit["text"])
            self.assertTrue(hit["truncated"])
            self.assertIn(hit["text"], body)
        scoped = search_videos(db, ["松树", "雪花", "风", "雾"], video_id="fake_p1")
        self.assertEqual(len(scoped["results"][0]["matches"][0]["text"]), 140)
        self.assertEqual(get_context(db, "fake_p1", 2, 0, 0)["paragraphs"][0]["text"], body)

    def test_weak_preview_keeps_adjacent_but_omits_distant_excerpt(self):
        distant = search_videos(self.db, ["墙", "山谷"])["results"][0]
        self.assertEqual(len(distant["matches"]), 1)
        self.assertEqual(distant["matched_keywords"], ["墙", "山谷"])
        hits = search_videos(self.db, ["松树", "雪花", "风", "雾"])["results"]
        self.assertEqual([m["paragraph"] for m in hits[1]["matches"]], [1, 2])

    def test_title_clue_is_separate_and_scoped_to_one_part(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        self.db.backup(db)
        db.row_factory = sqlite3.Row
        terms = ["松树", "雪花", "一面墙壁", "山谷入口"]
        ordinary = search_videos(db, terms)
        self.assertFalse(any("related_passage" in v for v in ordinary["results"]))
        db.execute("UPDATE videos SET title='冬日松树'")
        result = search_videos(db, terms)
        self.assertEqual(result["total"], ordinary["total"])
        first, second = result["results"]
        self.assertEqual(first["matches"], ordinary["results"][0]["matches"])
        self.assertEqual(first["matched_keywords"], ["松树", "雪花"])
        self.assertEqual(first["related_passage"], {"paragraph": 1, "text": "一面墙"})
        self.assertNotIn("related_passage", second)
        self.assertNotIn("related_passage", search_videos(db, terms[:3])["results"][0])
        self.assertNotIn("related_passage", search_videos(db, terms, video_id="fake_p1")["results"][0])
        self.assertEqual(search_videos(db, ["冬日", "雪花"])["total"], 0)

    def test_rare_term_beats_common_pair(self):
        # Both candidates match two words. The rare one occurs in one paragraph.
        hits = search_videos(self.db, ["松树", "雪花", "星空"])["results"]
        self.assertEqual(hits[0]["video_id"], "yt")

    def test_merged_release_parts(self):
        source = sqlite3.connect(self.root / "data/db/polished.db")
        self.addCleanup(source.close)
        source.execute("ALTER TABLE polished_documents ADD part_count INTEGER DEFAULT 1")
        src = "data/polished/bili_23191782/merged.md"

        def write(text):
            raw = text.encode()
            (self.root / src).write_bytes(raw)
            source.execute("DELETE FROM polished_documents WHERE video_id='BVtest'")
            source.execute("INSERT INTO polished_documents VALUES(?,?,?,?,?,?,?,?,?)",
                           ("BVtest", "bili_23191782", "合集", "2021-01-02",
                            "https://www.bilibili.com/video/BVtest?p=1&foo=bar",
                            "completed", src, hashlib.sha256(raw).hexdigest(), 2))
            source.commit()

        write("# 合集\n\n## P01 春\n\n樱花\n\n## P02\n\n冰川\n\n海豹")
        out = self.root / "merged.db"
        self.assertEqual(build(self.root, out), (5, 10))
        db = readonly(out)
        db.row_factory = sqlite3.Row
        self.addCleanup(db.close)
        self.assertEqual(search_videos(db, ["樱花", "冰川"])["total"], 0)
        hit, = search_videos(db, ["冰川"])["results"]
        self.assertEqual((hit["video_id"], hit["part"], hit["title"]), ("BVtest_p2", 2, "合集 P02"))
        self.assertEqual(hit["url"], "https://www.bilibili.com/video/BVtest?foo=bar&p=2")
        ctx = get_context(db, hit["video_id"], 1, before=8)
        self.assertEqual([r["text"] for r in ctx["paragraphs"]], ["冰川", "海豹"])
        self.assertEqual(search_videos(db, ["樱花"], video_id="BVtest_p2")["total"], 0)
        for broken in ("## P01\n\n春", "## P02\n\n冬\n\n## P01\n\n春",
                       "## P01\n\n春\n\n## P02", "## P01\n\n春\n\n## P01\n\n冬"):
            write("# 合集\n\n" + broken)
            with self.assertRaises(ValueError):
                build(self.root, out)
        self.assertEqual(get_context(db, "BVtest_p1", 1)["part"], 1)

    def test_adjacent_beats_scattered(self):
        hits = search_videos(self.db, ["墙", "山谷", "松树", "雪花"])["results"]
        self.assertEqual([m["paragraph"] for m in hits[0]["matches"]], [1, 2])
        self.assertEqual(hits[0]["matches"][0]["keywords"], ["墙"])
        self.assertEqual(set(hits[0]["matches"][1]["keywords"]), {"松树", "雪花"})

    def test_rank_and_parts(self):
        hits = search_videos(self.db, ["雪花", "松树"])["results"]
        self.assertEqual([v["video_id"] for v in hits], ["fake_p1", "fake_p2"])
        self.assertEqual(hits[0]["matches"][0]["paragraph"], 2)
        self.assertEqual(len(hits[1]["matches"]), 2)

    def test_context_and_single_character(self):
        self.assertEqual(search_videos(self.db, ["墙"])["total"], 1)
        rows = get_context(self.db, "fake_p1", 1, after=1)["paragraphs"]
        self.assertEqual([r["text"] for r in rows], ["一面墙", "松树和雪花"])
        with self.assertRaises(ValueError):
            get_context(self.db, "fake_p2", 3)

    def test_date_and_state(self):
        hits = search_videos(self.db, ["雪花"], "2020-01-03", "2020-01-03")
        self.assertEqual(hits["total"], 1)
        self.assertEqual(hits["results"][0]["status"], "completed_with_failures")
        self.assertEqual(hits["results"][0]["platform"], "youtube")

    def test_exact_after_fts(self):
        for terms in [["ABC"], ["同名"], ["星空", "松树"], ['" OR *']]:
            self.assertEqual(search_videos(self.db, terms)["total"], 0)
        self.assertEqual(search_videos(self.db, ["ab"])["total"], 1)

    def test_compact_verbatim_excerpt(self):
        for prefix in ("", "ß" * 200, "前" * 300):
            text = prefix + "松树和雪花" + "后" * 160
            snippet = excerpt(text, len(prefix.casefold()), 3, {"松树", "雪花"})
            self.assertEqual(len(snippet), 140)
            self.assertIn(snippet, text)
            self.assertIn("松树和雪花", snippet)
        tail = "前" * 200 + "雪花"
        self.assertTrue(excerpt(tail, 200, 0, {"雪花"}).endswith("雪花"))

    def test_duplicate_clue_suppressed(self):
        hits = search_videos(self.db, ["松树", "墙"])["results"]
        self.assertEqual(len(hits[0]["matches"]), 2)
        hits = search_videos(self.db, ["星空"])["results"]
        self.assertEqual(len(hits[0]["matches"]), 1)

    def test_bad_source_keeps_index(self):
        next(self.root.glob("data/polished/*/*.md")).write_bytes(b"broken")
        with self.assertRaisesRegex(ValueError, "Checksum"):
            build(self.root, self.idx)
        self.assertEqual(search_videos(self.db, ["雪花"])["total"], 3)

    def test_within_video_rank_limit_and_repeated_clue(self):
        hit = search_videos(self.db, ["星空", "雪花"], video_id="yt", limit=1)
        self.assertEqual((hit["total"], hit["total_paragraphs"]), (1, 2))
        self.assertEqual([m["paragraph"] for m in hit["results"][0]["matches"]], [1])
        rows = search_videos(self.db, ["星空"], video_id="yt")["results"][0]
        self.assertEqual([m["paragraph"] for m in rows["matches"]], [1, 2])
        self.assertEqual(rows["status"], "completed_with_failures")

    def test_within_video_scope(self):
        hits = search_videos(self.db, ["雪", "山谷"], video_id="fake_p2")
        self.assertEqual(hits["total_paragraphs"], 1)
        self.assertEqual(hits["results"][0]["video_id"], "fake_p2")
        self.assertEqual(hits["results"][0]["matches"][0]["text"], "雪花")
        for vid in ["fake_p2", "fake", "missing", "fake_p1' OR 1=1 --"]:
            self.assertEqual(search_videos(self.db, ["山谷"], video_id=vid)["results"], [])
        self.assertFalse(search_videos(self.db, ["山谷"], video_id="fake_p1", date_from="2020-01-02")["total"])
        for invalid in ("", "  ", 1):
            with self.assertRaises(ValueError):
                search_videos(self.db, ["雪花"], video_id=invalid)

    def test_within_video_rpc(self):
        req = dict(jsonrpc="2.0", id=1, method="tools/list")
        schema = handle(self.db, req)["result"]["tools"][0]["inputSchema"]
        self.assertIn("video_id", schema["properties"])
        self.assertNotIn("video_id", schema["required"])
        req.update(method="tools/call", params=dict(name="search_videos",
                   arguments={"video_id":"fake_p1", "keywords":["山谷", "沙漠"]}))
        data = json.loads(handle(self.db, req)["result"]["content"][0]["text"])
        self.assertEqual(data["results"][0]["matches"][0]["paragraph"], 3)
        self.assertIn("get_context", data["hint"])

    def test_variants_recall_and_independent_clues(self):
        self.assertEqual(search_videos(self.db, ["青松", "飘雪"])["total"], 0)
        hits = search_videos(self.db, ["青松|松树", "飘雪|雪花"])
        self.assertEqual(hits["total"], 2)
        self.assertEqual(hits["results"][0]["matched_keywords"], ["松树", "雪花"])
        self.assertEqual(hits["results"][0]["matches"][0]["text"], "松树和雪花")
        # Even multiple variants in one paragraph cannot satisfy a second clue.
        self.assertEqual(search_videos(self.db, ["松树|雪花", "小溪"])["total"], 0)
        self.assertEqual(search_videos(self.db, ["松树|雪花", "雪花|飘雪", "小溪"])["total"], 0)
        scoped = search_videos(self.db, ["繁星|星空", "青松|松树"], video_id="yt")
        self.assertEqual(scoped["results"][0]["matched_keywords"], ["星空"])
        for group in ("|青松", "青松| "):
            with self.assertRaises(ValueError):
                search_videos(self.db, [group])
        self.assertEqual(search_videos(self.db, ["松树|甲|乙|雪花"])["total"], 2)

    def test_optional_synonyms_preserve_anchors_and_limit_expansion(self):
        aliases = {"青松": ["青松", "", "雪花", "松树", "落叶", "星空"], "山谷": "星空"}
        data = search_videos(self.db, ["青松", "雪花"], synonyms=aliases)
        self.assertEqual(data, search_videos(self.db, ["青松|松树|落叶", "雪花"]))
        self.assertEqual(data["total"], 2)
        scoped = search_videos(self.db, ["青松"], synonyms={"青松":"松树"}, video_id="fake_p2")
        self.assertEqual(scoped["results"][0]["matches"][0]["keywords"], ["松树"])
        for invalid in (["松树"], {"青松": [42]}):
            with self.assertRaises(ValueError):
                search_videos(self.db, ["青松"], synonyms=invalid)

    def test_builtin_vocabulary(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        self.db.backup(db)
        db.row_factory = sqlite3.Row
        for vid, text in [
            ("a", "宿舍把门开个缝，打游戏。拉康讲凝视。弗洛伊德讲无意识。小孩给老爸打个电话。"),
            ("z", "宿舍把门开个缝。这里也讲凝视。还有无意识。父母送我读大学。"),
            ("other", "寝室和宿舍。拉康讲精神分析。"),
        ]:
            db.execute("INSERT INTO videos(video_id,title) VALUES(?,?)", (vid, vid))
            pid = db.execute("INSERT INTO passages VALUES(?,1,?)", (vid, text)).lastrowid
            db.execute("INSERT INTO pairs(rowid,tokens) VALUES(?,?)", (pid, grams(text)))

        def ids(*words):
            return [v["video_id"] for v in search_videos(db, list(words))["results"]]

        self.assertEqual(ids("寝室", "宿舍", "门别关严"), ["z", "a"])
        self.assertEqual(ids("寝室", "门别关严", "玩电脑"), ["z", "a"])
        self.assertEqual(ids("寝室", "门别关严", "小朋友"), ["a", "z"])
        self.assertEqual(ids("爸妈", "上大学"), ["z"])
        self.assertEqual(ids("爸爸", "打电话"), ["a"])
        self.assertEqual(ids("玩电脑"), [])
        self.assertEqual(ids("凝视"), ["z", "a"])
        self.assertEqual(ids("无意识"), ["z", "a"])
        self.assertEqual(ids("无意识", "精神分析"), [])
        self.assertEqual(ids("Lacan", "凝视"), ["a"])
        hit = search_videos(db, ["寝室"], video_id="a")["results"][0]
        self.assertEqual(hit["matched_keywords"], ["宿舍"])

    def test_synonym_budget_and_local_evidence_hint(self):
        budget = QuestionBudget()
        def invoke(name, **args):
            req = dict(jsonrpc="2.0", id=1, method="tools/call",
                       params=dict(name=name, arguments=args))
            return json.loads(handle(self.db, req, budget)["result"]["content"][0]["text"])
        data = invoke("search_videos", keywords=["青松", "雪花"], synonyms={"青松":["松树"]})
        self.assertEqual(data["total"], 2)
        self.assertEqual(budget.strong, {"fake_p1"})
        ctx = invoke("get_context", video_id="fake_p1", paragraph=2, before=0, after=0)
        self.assertIn("未确认", ctx["hint"])
        self.assertIn("局部", ctx["hint"])
        self.assertEqual(ctx["paragraphs"], [{"paragraph": 2, "text": "松树和雪花"}])

    def test_verification_limits_are_independent_and_question_local(self):
        budget = QuestionBudget()
        def call(**args):
            req = dict(jsonrpc="2.0", id=1, method="tools/call",
                       params=dict(name="search_videos" if "keywords" in args else "get_context",
                                   arguments=args))
            return json.loads(handle(self.db, req, budget)["result"]["content"][0]["text"])
        call(keywords=["松树|雪花", "山谷", "小溪"])
        self.assertFalse(budget.strong)
        for vid in ["fake_p2", "yt"]:
            self.assertIn("results", call(video_id=vid, keywords=["雪花"]))
            self.assertTrue(call(keywords=["雪花"], video_id=vid)["verification_stopped"])
            self.assertIn("paragraphs", call(video_id=vid, paragraph=1))
        self.assertTrue(call(video_id="fake_p1", paragraph=2)["verification_stopped"])
        self.assertTrue(call(video_id="fake_p1", keywords=["松树"])["verification_stopped"])
        call(keywords=["松树|青松", "雪花"])
        self.assertEqual(budget.strong, {"fake_p1"})
        self.assertIn("paragraphs", call(video_id="fake_p1", paragraph=2))
        self.assertIn("results", call(video_id="fake_p1", keywords=["松树"]))
        self.assertTrue(call(video_id="fake_p1", paragraph=3)["verification_stopped"])
        budget = QuestionBudget()
        self.assertIn("paragraphs", call(video_id="fake_p1", paragraph=3))

    def test_question_budget_counts_pages_without_blocking_verification(self):
        budget = QuestionBudget()
        def call(name="search_videos", **kwargs):
            req = dict(jsonrpc="2.0", id=1, method="tools/call",
                       params=dict(name=name, arguments=kwargs))
            return handle(self.db, req, budget)["result"]

        def data(**kwargs):
            return json.loads(call(**kwargs)["content"][0]["text"])

        self.assertTrue(call(keywords=[])["isError"])
        empty = data(keywords=["沙漠"])
        self.assertEqual(empty["total"], 0)
        self.assertEqual(empty["global_remaining"], 2)
        self.assertIn("synonyms", empty["hint"])
        first = data(keywords=["雪花"], limit=1)
        self.assertIn("仅剩一次", first["hint"])
        self.assertEqual(first["global_remaining"], 1)
        last = data(keywords=["雪花"], offset=first["next_offset"], limit=1)
        self.assertTrue(last["results"])
        self.assertNotIn("next_offset", last)
        self.assertIn("已结束", last["hint"])
        self.assertEqual(last["global_remaining"], 0)
        self.assertNotIn("synonyms", last["hint"])
        blocked = data(keywords=["松树"])
        self.assertTrue(blocked["search_stopped"])
        self.assertEqual(blocked["global_remaining"], 0)
        scoped = data(keywords=["松树"], video_id="fake_p1")
        self.assertEqual(scoped["total"], 1)
        self.assertEqual(scoped["global_remaining"], 0)
        self.assertIn("全库已结束", scoped["hint"])
        self.assertNotIn("isError", call("get_context", video_id="fake_p1", paragraph=2))
        self.assertTrue(data(keywords=["雪花"])["search_stopped"])
        budget = QuestionBudget()
        fresh = data(keywords=["雪花"])
        self.assertEqual(fresh["total"], 3)
        self.assertEqual(fresh["global_remaining"], 2)

    def test_shared_server_does_not_pool_questions(self):
        req = dict(jsonrpc="2.0", id=1, method="tools/call",
                   params=dict(name="search_videos", arguments={"keywords":["松树"]}))
        for _ in range(6):
            response = handle(self.db, req)["result"]
            self.assertNotIn("global_remaining", json.loads(response["content"][0]["text"]))
            self.assertEqual(json.loads(response["content"][0]["text"])["total"], 2)

    def test_optional_search_paths(self):
        req = dict(jsonrpc="2.0", id=1, method="tools/call",
                   params=dict(name="search_videos", arguments={"keywords":["松树"]}))
        def hint():
            response = handle(self.db, req)["result"]
            return json.loads(response["content"][0]["text"])["hint"]

        global_hint = hint()
        self.assertIn("video_id", global_hint)
        self.assertIn("跳过", global_hint)
        self.assertIn("get_context", global_hint)
        req["params"]["arguments"]["video_id"] = "fake_p1"
        self.assertIn("get_context", hint())
        req["params"]["arguments"]["video_id"] = "yt"
        self.assertIn("无匹配", hint())

    def test_search_guidance(self):
        for terms, clue in [(["松树 雪花"], "空格"), (["沙漠"], "无候选"), (["松树"], "get_context核对")]:
            req = dict(jsonrpc="2.0", id=1, method="tools/call",
                       params=dict(name="search_videos", arguments={"keywords":terms}))
            response = handle(self.db, req)["result"]
            self.assertIn(clue, json.loads(response["content"][0]["text"])["hint"])

    def test_rewrite_and_source_guidance(self):
        req = dict(jsonrpc="2.0", id=1, method="tools/call",
                   params=dict(name="search_videos", arguments={"keywords": ["沙漠"]}))
        def message():
            response = handle(self.db, req)["result"]
            return json.loads(response["content"][0]["text"])["hint"]
        self.assertIn("保留1至2条独特线索", message())
        req["params"]["arguments"] = {"keywords": ["松树"]}
        self.assertIn("勿全换", message())
        req["params"] = dict(name="get_context", arguments=dict(video_id="fake_p1", paragraph=2))
        self.assertIn("关键区别", message())
        self.assertIn("指出缺证", message())

    def test_rpc(self):
        req = dict(jsonrpc="2.0", method="notifications/initialized")
        self.assertIsNone(handle(self.db, req))
        req.update(id=1, method="tools/call", params=dict(name="search_videos", arguments={"keywords":[]}))
        self.assertTrue(handle(self.db, req)["result"]["isError"])
        req["params"]["name"] = "missing"
        self.assertEqual(handle(self.db, req)["error"]["code"], -32602)


if __name__ == "__main__":
    unittest.main()
