#!/usr/bin/env python3
"""音声処理後から成果物の配置までを、仮の発話と時刻で再現する回帰検査。"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

import output_paths as paths
import pipeline
from check_output import frames
from layout_settings import width
from learn import totals
from telop_files import Cue, channel_kinds, read_srt, read_xml, select_cue_kinds


class WorkflowTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(prefix="テロップ検証_")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.root / "素材提供" / "案件確認" / "日本語 素材.mp4"
        self.source.parent.mkdir(parents=True)
        self.source.touch()
        workspace = patch.object(paths, "workspace_root", return_value=self.root)
        workspace.start()
        self.addCleanup(workspace.stop)
        self.work, self.result = paths.locations(self.source)
        self.work.mkdir(parents=True)

    def transcription(self, rows: list[tuple[str, float, float, str]], duration: float | None = None,
                      *, low_confidence: dict[int, str] | None = None) -> None:
        segments = []
        for n, (speaker, start, end, text) in enumerate(rows, 1):
            step = (end - start) / len(text)
            chars = [[c, start + k * step, start + (k + 1) * step] for k, c in enumerate(text)]
            segments.append(dict(id=n, start=start, end=end, speaker=speaker, text=text, chars=chars))
            if low_confidence and n in low_confidence:
                segments[-1]["low_confidence"] = low_confidence[n]
        data = {"source": {"path": str(self.source), "start": 0, "audio_duration_sec": duration}, "segments": segments}
        (self.work / "transcript.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def finish(self, edits: str, *options: str) -> tuple[int, str]:
        (self.work / "edits.tsv").write_text("id\ttext\n" + edits, encoding="utf-8")
        return self.run_pipeline("finish", "--input", str(self.source), "--refresh-rules", "--no-learn", *options)

    def run_pipeline(self, *arguments: str) -> tuple[int, str]:
        argv = ["pipeline.py", *arguments]
        output = io.StringIO()
        with patch.dict(os.environ, TELOP_KNOWLEDGE_DIR=str(self.root / "学習隔離")), patch.object(sys, "argv", argv):
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                try:
                    code = pipeline.main()
                except SystemExit as exc:
                    code = int(exc.code or 0)
        return code, output.getvalue()

    def fingerprint(self) -> dict[str, str]:
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.result.iterdir() if p.is_file()}

    def test_finish_and_invalid_edits_keep_published_files(self) -> None:
        self.transcription([
            ("kobayashi", .2, 3.2, "制度の概要ですここまでが説明です"),
            ("staff", 3.4, 4.8, "もう一度お願いします"),
        ])
        code, log = self.finish("1\t制度の概要です↵ここまでが説明です\n")
        self.assertEqual(0, code, log)
        self.assertIn("成果物", log)
        whole = read_srt(self.result / "テロップ_全体.srt", strict=True)
        xml = read_xml(self.result / "テロップ_話者別.xml", strict=True)
        self.assertEqual(("制度の概要です", "ここまでが説明です"), whole[0].lines)
        self.assertEqual({2, 3}, {cue.track for cue in xml})
        self.assertEqual(sorted(map(frames, whole)), sorted(map(frames, xml)))
        self.assertTrue((self.result / "テロップ_確認結果.md").is_file())
        self.assertIn("聞き直し候補 0 行", log)
        self.assertRegex(log, r"所要時間　finish \d+\.\d{2} 秒")
        before = self.fingerprint()
        for invalid in ("@staff", "本文｜@staff", "本文↵@staff 別の話者"):
            with self.subTest(invalid=invalid):
                code, log = self.finish(f"1\t{invalid}\n")
                self.assertNotEqual(0, code, log)
                self.assertEqual(before, self.fingerprint())

    def test_neighbor_audit_uses_all_corrected_rows(self) -> None:
        self.transcription([("kobayashi", 1, 2, "からね"), ("kobayashi", 2, 4, "今の話です")])
        override = self.work / "override"
        override.mkdir()
        (override / "notation.csv").write_text(
            "id,from,to,match,mode,scope,note,source\n"
            "N999,からネ,からな,literal,auto,any,初版,fixture\n"
            "N999,からネ,からね,literal,auto,any,更新,fixture\n",
            encoding="utf-8",
        )
        code, log = self.finish("1\t<削除>\n2\t今の話ですからネ\n", "--no-publish")
        self.assertEqual(0, code, log)
        self.assertIn("今の話ですからね", (self.work / "proofread.tsv").read_text(encoding="utf-8"))

    def test_adjacent_number_and_unit_share_a_line(self) -> None:
        self.transcription([("kobayashi", 1, 1.4, "1"), ("kobayashi", 1.4, 2, "円")])
        code, log = self.finish("", "--no-publish")
        self.assertEqual(0, code, log)
        cards = json.loads((self.work / "telops.json").read_text(encoding="utf-8"))["telops"]
        self.assertEqual([(["1円"], ["1", "2"])], [(card["lines"], card["ids"]) for card in cards])

    def test_rules_override_rejects_an_inconsistent_frame_rate(self) -> None:
        self.transcription([("kobayashi", 1, 3, "制度の概要を説明します")])
        override = self.work / "override"
        override.mkdir()
        (override / "layout.json").write_text('{"fps":{"timebase":25,"ntsc":false,"value":25}}', encoding="utf-8")
        code, log = self.finish("", "--no-publish")
        self.assertNotEqual(0, code, log)
        self.assertIn("fps は 29.97", log)
        self.assertFalse((self.work / "export").exists())

    def test_standalone_export_uses_the_snapshot_and_speaker_track_color(self) -> None:
        self.transcription([("staff", 1, 3, "制度の概要を教えてください")])
        override = self.work / "override"
        override.mkdir()
        (override / "speakers.json").write_text('{"speakers":{"staff":{"track":4}}}', encoding="utf-8")
        code, log = self.finish("", "--no-publish")
        self.assertEqual(0, code, log)
        pipeline.run("export_telops", str(self.work), "--name", "再出力", quiet=True)
        export = self.work / "export"
        pipeline.run("check_output", str(export), "--name", "再出力", quiet=True)
        xml = ET.parse(export / "再出力.xml")
        tracks = xml.findall("./sequence/media/video/track")
        self.assertEqual(4, len(tracks))
        color = tracks[3].find("./generatoritem/effect/parameter[parameterid='fontcolor']/value")
        self.assertIsNotNone(color)
        self.assertEqual([255, 255, 200, 120], [int(color.findtext(key)) for key in ("alpha", "red", "green", "blue")])

    def test_moved_work_uses_local_transcription_before_the_previous_path(self) -> None:
        self.transcription([("staff", 1, 3, "制度の概要を教えてください")])
        paths.write_info(self.work, paths.source_id(self.source), source=self.source)
        code, log = self.finish("", "--no-publish")
        self.assertEqual(0, code, log)
        local_path = self.work / "transcript.json"
        local = json.loads(local_path.read_text(encoding="utf-8"))
        other = self.root / "別の素材.mp4"
        wrong = dict(local, source=dict(local["source"], path=str(other)))
        previous_path = self.root / "以前の文字起こし.json"
        previous_path.write_text(json.dumps(wrong), encoding="utf-8")
        record_path = self.work / "proofread.json"
        record = json.loads(record_path.read_text(encoding="utf-8"))
        record["transcript"] = str(previous_path)
        record_path.write_text(json.dumps(record), encoding="utf-8")
        code, log = self.run_pipeline("finish", "--dir", str(self.work), "--no-learn")
        self.assertEqual(0, code, log)
        self.assertTrue((self.result / "テロップ_全体.srt").is_file())
        before = self.fingerprint()
        local_path.write_text(json.dumps(wrong), encoding="utf-8")
        code, log = self.run_pipeline("finish", "--dir", str(self.work), "--no-learn", "--refresh-rules")
        self.assertNotEqual(0, code, log)
        self.assertIn("素材情報と文字起こしの素材が異なります", log)
        self.assertEqual(before, self.fingerprint())

    def test_an_interrupted_first_publication_preserves_an_existing_note(self) -> None:
        self.transcription([("kobayashi", 1, 3, "制度の概要を説明します")])
        self.result.mkdir(parents=True)
        note = self.result / "編集メモ.txt"
        note.write_text("既存の手元メモ", encoding="utf-8")
        previous = paths.previous_location(self.result)
        rename = Path.rename

        def interrupt_after_backup(path: Path, target: Path) -> Path:
            moved = rename(path, target)
            if path == self.result and target == previous:
                raise KeyboardInterrupt
            return moved

        with patch.object(Path, "rename", interrupt_after_backup), self.assertRaises(KeyboardInterrupt):
            self.finish("")
        self.assertTrue(previous.is_dir())
        self.assertFalse(self.result.exists())
        code, log = self.finish("")
        self.assertEqual(0, code, log)
        self.assertEqual("既存の手元メモ", note.read_text(encoding="utf-8"))
        self.assertTrue((self.result / "テロップ_全体.srt").is_file())

    def test_listening_candidates_are_visible_even_without_warnings(self) -> None:
        self.transcription([("kobayashi", 1, 3, "制度の概要を説明します")], low_confidence={1: "概要"})
        code, log = self.finish("")
        self.assertEqual(0, code, log)
        self.assertIn("注意 0 項目・聞き直し候補 1 行（うち書き換え 0）", log)
        report = (self.result / "テロップ_確認結果.md").read_text(encoding="utf-8")
        self.assertIn("[聞き直し候補 1 行（うち書き換え 0）](テロップ_聞き直し.md)", report)
        self.assertIn("00:01", (self.result / "テロップ_聞き直し.md").read_text(encoding="utf-8"))
        code, log = self.finish("1\t制度の要点を説明します\n", "--no-publish")
        self.assertEqual(0, code, log)
        self.assertIn("注意 1 項目・聞き直し候補 1 行（うち書き換え 1）", log)
        self.assertIn("[聞き直し候補 1 行（うち書き換え 1）](listen.md)",
                      (self.work / "テロップ_確認結果.md").read_text(encoding="utf-8"))

    def test_meaning_changes_and_notes_are_carried_to_delivery(self) -> None:
        self.transcription([
            ("kobayashi", 1, 3, "売り主から借ります"),
            ("staff", 4, 6, "期限は２０２７年３月末です"),
            ("kobayashi", 7, 10, "買主は2棟　売主は3棟です"),
        ])
        (self.work / "聞き直しメモ.md").write_text("- 00:04 期限の根拠を確認\n", encoding="utf-8")
        code, log = self.finish("1\t買主から借ります\n2\t期限は2027年3月末です\n3\t買主は3棟 売主は2棟です\n")
        self.assertEqual(0, code, log)
        self.assertIn("意味に関わる語の変更 2 行・校正メモあり", log)
        review = (self.work / "review.md").read_text(encoding="utf-8")
        self.assertIn("意味に関わる語「売主」", review)
        self.assertIn("意味に関わる語「期限、2027年、3月末」", review)
        listen = (self.result / "テロップ_聞き直し.md").read_text(encoding="utf-8")
        self.assertIn("- 00:04 期限の根拠を確認", listen)
        self.assertIn("id 1 00:01.00 「売主」→「買主」", listen)
        self.assertIn("id 3 00:07.00 「買主、2棟、売主、3棟」→「買主、3棟、売主、2棟」", listen)
        self.assertNotIn("id 2", listen)

    def test_filler_removal_preserves_meaningful_yo_wa(self) -> None:
        self.transcription([
            ("kobayashi", 1, 4, "だから、要は、全部売却する必要ないからね"),
            ("kobayashi", 5, 8, "この戦略の要はここです"),
            ("staff", 9, 12, "「要は」という表現ですね"),
        ])
        code, log = self.finish("1\tだから全部売却する必要はないからね\n")
        self.assertEqual(0, code, log)
        draft = (self.work / "draft.tsv").read_text(encoding="utf-8")
        self.assertIn("だから 全部売却する必要ないからね", draft)
        captions = read_srt(self.result / "テロップ_全体.srt", strict=True)
        self.assertEqual("だから全部売却する必要はないからねこの戦略の要はここです「要は」という表現ですね",
                         "".join("".join(cue.lines) for cue in captions))

    def test_review_surfaces_a_cluster_of_collapsed_timestamps(self) -> None:
        self.transcription([
            ("kobayashi", 1, 3, "では詳しく説明します"),
            ("staff", 4, 6, "よろしくお願いします"),
        ])
        source = self.work / "transcript.json"
        data = json.loads(source.read_text(encoding="utf-8"))
        for char in data["segments"][0]["chars"][2:]:
            char[1:3] = [3, 3]
        source.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        code, log = self.finish("")
        self.assertEqual(0, code, log)
        review = (self.work / "review.md").read_text(encoding="utf-8")
        self.assertIn("時刻集中 00:03.0 に 8 字が同時刻", review)
        self.assertEqual(1, review.count("時刻集中"))

    def test_layout_does_not_rewrite_number_or_delay_another_speaker(self) -> None:
        self.transcription([
            ("kobayashi", .0, 1.2, "2030年に着工赤です青です黄です白です黒です紫です"),
            ("staff", 1.3, 2.3, "ここから別の話です"),
        ])
        code, log = self.finish("1\t2030↵年に着工｜赤です｜青です｜黄です｜白です｜黒です｜紫です\n")
        if code:  # 語中の強制改行を拒否する場合も、誤変換した成果物は公開しない
            self.assertFalse(self.result.exists(), log)
            code, log = self.finish("1\t2030年に着工｜赤です｜青です｜黄です｜白です｜黒です｜紫です\n")
        self.assertEqual(0, code, log)
        whole = read_srt(self.result / "テロップ_全体.srt", strict=True)
        self.assertNotIn("2,030", "".join("".join(cue.lines) for cue in whole))
        staff = read_srt(self.result / "テロップ_話者_スタッフ.srt", strict=True)
        self.assertAlmostEqual(1.3, staff[0].start, delta=.07)
        self.assertLessEqual(whole[-1].end, 2.4)
        report = (self.result / "テロップ_確認結果.md").read_text(encoding="utf-8")
        self.assertIn("最短未満", report)
        self.assertIn("id 1", report)

    def test_automatic_line_break_moves_off_a_prohibited_line_start(self) -> None:
        first = "北海道と東京を2拠点にするとかさ"
        second = "っていうことを"
        self.transcription([
            ("kobayashi", 1, 4, first + second),
            ("staff", 4, 5, "次の質問です"),
        ])
        expected = {
            " ": ("北海道と東京を2拠点に", "するとかさっていうことを"),
            "↵": (first, second),
        }
        for separator, lines in expected.items():
            with self.subTest(separator=separator):
                code, log = self.finish(f"1\t{first}{separator}{second}｜\n")
                self.assertEqual(0, code, log)
                data = json.loads((self.work / "telops.json").read_text(encoding="utf-8"))
                cues = data["telops"]
                self.assertEqual([lines, ("次の質問です",)], [tuple(cue["lines"]) for cue in cues])
                self.assertEqual(["kobayashi", "staff"], [cue["speaker"] for cue in cues])
                self.assertEqual([(30, 120), (120, 150)],
                                 [(cue["start_frame"], cue["end_frame"]) for cue in cues])

    def test_automatic_line_break_uses_a_candidate_that_fits_two_lines(self) -> None:
        left = "今回の話を聞いて"
        right = "やっぱりこれはいらないと思う"
        self.transcription([("kobayashi", 1, 4, left + right)])
        code, log = self.finish(f"1\t{left}{right[0]} {right[1:]}\n")
        self.assertEqual(0, code, log)
        cues = read_srt(self.result / "テロップ_全体.srt", strict=True)
        self.assertEqual([(left, right)], [cue.lines for cue in cues])

    def test_automatic_pagination_follows_context_without_a_reference(self) -> None:
        lines = ("申込書を記入してください", "その後に本人確認書類を提出します",
                 "受付が終わったら控えを保管します", "次の連絡をお待ちください")
        self.transcription([("kobayashi", 1, 9, "".join(lines)), ("staff", 9, 10, "わかりました")], duration=10)
        code, log = self.finish("")
        self.assertEqual(0, code, log)
        data = json.loads((self.work / "telops.json").read_text(encoding="utf-8"))
        fit = data["display_fit"]
        self.assertEqual((1248, 64, 19, 2),
                         (fit["width_px"], fit["font_px"], fit["line_chars_max"], fit["lines_max"]))
        srt = read_srt(self.result / "テロップ_全体.srt", strict=True)
        xml = read_xml(self.result / "テロップ_話者別.xml", strict=True)
        self.assertEqual([lines[:2], lines[2:], ("わかりました",)], [cue.lines for cue in srt])
        self.assertEqual(list(map(frames, srt)), sorted(map(frames, xml)))
        self.assertEqual([30, 150, 270], [cue["start_frame"] for cue in data["telops"]])

    def test_larger_text_limits_both_columns_and_rows(self) -> None:
        text = "これは100万円を相続するときに必要な資料です提出期限が過ぎると書類を確認できなくなります"
        self.transcription([("kobayashi", 1, 8, text)])
        override = self.work / "override"
        override.mkdir()
        (override / "styles.json").write_text('{"xml_text": {"size_px_1080": 96}}', encoding="utf-8")
        code, log = self.finish("")
        self.assertEqual(0, code, log)
        converted = read_srt(self.result / "テロップ_全体.srt", strict=True)
        self.assertEqual(text, "".join(line for cue in converted for line in cue.lines))
        self.assertTrue(all(len(cue.lines) == 1 and width(cue.lines[0]) <= 13 for cue in converted))
        self.assertTrue(any("100万円" in cue.lines[0] for cue in converted))
        report = (self.result / "テロップ_確認結果.md").read_text(encoding="utf-8")
        self.assertIn("文字サイズ 96 px", report)
        self.assertIn("1行は全角換算 13 字まで、1枚は 1 行まで", report)
        first, second = "入ってくるタイミングって遅いけど", "出ていく方が先に増えるって話だよな"
        self.transcription([("kobayashi", 1, 8, first + second)])
        code, log = self.finish(f"1\t{first}↵{second}\n")
        self.assertEqual(0, code, log)
        cues = read_srt(self.result / "テロップ_全体.srt", strict=True)
        self.assertTrue(all(len(cue.lines) == 1 and width(cue.lines[0]) <= 13 for cue in cues))
        parts = [cue.lines[0] for cue in cues]
        self.assertEqual(first + second, "".join(parts))
        self.assertIn(first, ["".join(parts[:i]) for i in range(1, len(parts))])

    def test_layout_reference_repeats_cuts_and_keeps_manual_layout(self) -> None:
        first = "この手続きは簡単です"
        second = "次の書類も確認してください"
        answer = "準備する書類はこちらです"
        self.transcription([
            ("kobayashi", 1, 5, first + second),
            ("staff", 5, 7, answer),
        ])
        edit = "2\t準備する書類は↵こちらです\n"
        code, log = self.finish(edit)
        self.assertEqual(0, code, log)
        original = read_srt(self.result / "テロップ_全体.srt", strict=True)
        reference = self.work / "組版参照.txt"
        reference.write_text(f"{first}\n次の書類も↵確認してください\n{answer}\n", encoding="utf-8")
        code, log = self.finish(edit)
        self.assertEqual(0, code, log)
        made = read_srt(self.result / "テロップ_全体.srt", strict=True)
        self.assertNotEqual(original, made)
        self.assertEqual([(first,), ("次の書類も", "確認してください"), ("準備する書類は", "こちらです")],
                         [cue.lines for cue in made])
        self.assertEqual(frames(original[-1]), frames(made[-1]))
        report = (self.result / "テロップ_確認結果.md").read_text(encoding="utf-8")
        self.assertIn(hashlib.sha256(reference.read_bytes()).hexdigest(), report)
        fingerprint = self.fingerprint()
        code, log = self.finish(edit)
        self.assertEqual(0, code, log)
        self.assertEqual(fingerprint, self.fingerprint())
        reference.write_text("関係のない資料の文章をここに置きます。\n", encoding="utf-8")
        code, log = self.finish(edit)
        self.assertEqual(0, code, log)
        self.assertEqual(original, read_srt(self.result / "テロップ_全体.srt", strict=True))
        fingerprint = self.fingerprint()
        reference.write_text("前半↵後半↵続き\n", encoding="utf-8")
        code, log = self.finish(edit)
        self.assertNotEqual(0, code, log)
        self.assertIn("↵ は1個まで", log)
        self.assertEqual(fingerprint, self.fingerprint())

    def test_reviewed_srt_changes_wrap_without_moving_a_caption(self) -> None:
        first, second = "この資料は来週", "確認してください"
        answer = "その方法で進めましょう"
        self.transcription([("kobayashi", 1, 4, first + second), ("staff", 4, 6, answer)])
        edit = "2\tその方法で↵進めましょう\n"
        code, log = self.finish(edit)
        self.assertEqual(0, code, log)
        baseline = json.loads((self.work / "telops.json").read_text(encoding="utf-8"))["telops"]
        reference = self.work / "改行参照.srt"
        reference.write_text(
            f"1\n00:01:40,000 --> 00:01:42,000\n{first}\n{second}\n\n"
            f"2\n00:01:42,000 --> 00:01:45,000\n{answer}\n", encoding="utf-8")
        code, log = self.finish(edit)
        self.assertEqual(0, code, log)
        data = json.loads((self.work / "telops.json").read_text(encoding="utf-8"))
        actual = data["telops"]
        self.assertEqual([[first, second], ["その方法で", "進めましょう"]], [t["lines"] for t in actual])
        stable = lambda cues: [{k: v for k, v in cue.items() if k != "lines"} for cue in cues]
        self.assertEqual(stable(baseline), stable(actual))
        self.assertEqual(1, data["wrap_reference"]["adjusted_cards"])

    def test_wide_manual_line_is_reflowed_within_its_boundaries(self) -> None:
        opening = "条件はここまでです"
        long_line = "この後に確認する内容を説明しますさらに必要な資料もお伝えします"
        close = "次の条件です"
        next_line = "明日から確認します"
        self.transcription([
            ("kobayashi", 0, 1, "前提です"),
            ("kobayashi", 1, 8, opening + long_line + close + next_line),
            ("staff", 8, 10, "ひとつ質問です"),
        ])
        code, log = self.finish(f"2\t{opening}↵{long_line}｜{close}↵{next_line}\n", "--no-publish")
        self.assertEqual(0, code, log)
        cues = json.loads((self.work / "telops.json").read_text(encoding="utf-8"))["telops"]
        self.assertEqual([
            ["前提です"], [opening], ["この後に確認する内容を説明します", "さらに必要な資料もお伝えします"],
            [close, next_line], ["ひとつ質問です"],
        ], [cue["lines"] for cue in cues])
        self.assertFalse(any("wide" in cue["flags"] for cue in cues))
        self.assertEqual(("staff", 240), (cues[-1]["speaker"], cues[-1]["start_frame"]))
        report = (self.work / "テロップ_確認結果.md").read_text(encoding="utf-8")
        self.assertIn("自動で組み直しました（id 2）", report)

    def test_wide_manual_line_keeps_a_word_that_cannot_be_split(self) -> None:
        left = "説明の前提です"
        right = "インターナショナルコミュニケーションマネジメントシステム"
        self.transcription([("kobayashi", 1, 5, left + right)])
        code, log = self.finish(f"1\t{left}↵{right}\n", "--no-publish")
        self.assertEqual(0, code, log)
        cues = json.loads((self.work / "telops.json").read_text(encoding="utf-8"))["telops"]
        self.assertEqual([[left, right]], [cue["lines"] for cue in cues])
        self.assertIn("wide", cues[0]["flags"])

    def test_wide_manual_line_keeps_its_layout_when_no_frame_is_available(self) -> None:
        left = "だから見るべきはこの物価のニュースよりも"
        right = "自分の家計簿の増加率だったりする"
        self.transcription([("kobayashi", .98, .995, left + right)], duration=1)
        code, log = self.finish(f"1\t{left}↵{right}\n")
        self.assertEqual(0, code, log)
        cues = read_srt(self.result / "テロップ_全体.srt", strict=True)
        self.assertEqual([(left, right)], [cue.lines for cue in cues])
        self.assertLessEqual(cues[0].end, 1)
        report = (self.result / "テロップ_確認結果.md").read_text(encoding="utf-8")
        self.assertIn("指定改行を維持しました（id 1）", report)

    def test_last_caption_fits_the_source_duration(self) -> None:
        self.transcription([("kobayashi", .8, .99, "終わりです")], duration=1)
        code, log = self.finish("")
        self.assertEqual(0, code, log)
        cues = read_srt(self.result / "テロップ_全体.srt", strict=True)
        self.assertLessEqual(cues[-1].end, 1)
        self.assertIn("素材の終端", (self.result / "テロップ_確認結果.md").read_text(encoding="utf-8"))

    def test_adjacent_repetition_keeps_the_proofread_order(self) -> None:
        self.transcription([
            ("kobayashi", 1, 2, "順序を確認します"),
            ("staff", 2.25, 5, "続いて同じ方法を使います"),
        ])
        code, log = self.finish("1\t順序を確認します｜同じ方法を使います\n2\t続いて｜同じ方法を使います\n",
                                "--no-publish")
        self.assertEqual(0, code, log)
        cues = json.loads((self.work / "telops.json").read_text(encoding="utf-8"))["telops"]
        self.assertEqual([["順序を確認します"], ["同じ方法を使います"], ["続いて"], ["同じ方法を使います"]],
                         [cue["lines"] for cue in cues])
        self.assertEqual(["kobayashi", "kobayashi", "staff", "staff"], [cue["speaker"] for cue in cues])
        self.assertAlmostEqual(2.25, cues[2]["start"], delta=.034)

    def test_repeated_words_keep_the_times_of_their_own_row(self) -> None:
        for speaker, suffix, raw, edited in (
            ("staff", "はい", "はい", "はい"),
            ("kobayashi", "はい", "はい", "はい"),
            ("staff", "はい確認", "はい確認中", "はい確認済み"),
        ):
            with self.subTest(speaker=speaker, edited=edited):
                self.transcription([
                    ("kobayashi", 0, 1.1, f"ここまでです{suffix}"),
                    (speaker, 3, 4, raw),
                ])
                code, log = self.finish(f"1\tここまでです｜\n2\t{edited}\n", "--no-publish")
                self.assertEqual(0, code, log)
                cues = json.loads((self.work / "telops.json").read_text(encoding="utf-8"))["telops"]
                self.assertEqual([["ここまでです"], [edited]], [cue["lines"] for cue in cues])
                self.assertEqual(speaker, cues[1]["speaker"])
                self.assertEqual(90, cues[1]["start_frame"])

    def test_words_moved_across_adjacent_rows_keep_their_times(self) -> None:
        self.transcription([
            ("kobayashi", 1, 3, "準備します申込書を"),
            ("kobayashi", 3.5, 5, "提出します"),
            ("kobayashi", 6, 9, "受付後に内容を確認します"),
        ])
        edits = "1\t準備します｜\n2\t申込書を提出します｜受付後に｜\n3\t内容を確認します\n"
        code, log = self.finish(edits, "--no-publish")
        self.assertEqual(0, code, log)
        cues = json.loads((self.work / "telops.json").read_text(encoding="utf-8"))["telops"]
        self.assertEqual([["準備します"], ["申込書を提出します"], ["受付後に"], ["内容を確認します"]],
                         [cue["lines"] for cue in cues])
        self.assertAlmostEqual(1 + 2 * len("準備します") / len("準備します申込書を"), cues[1]["start"], delta=.034)
        self.assertAlmostEqual(6, cues[2]["start"], delta=.034)

    def test_linked_export_cannot_modify_published_files(self) -> None:
        self.transcription([("kobayashi", .2, 2, "置き換えを防ぎます")])
        self.result.mkdir(parents=True)
        sentinel = self.result / "テロップ_全体.srt"
        sentinel.write_text("手元の成果物", encoding="utf-8")
        try:
            (self.work / "export").symlink_to(self.result, target_is_directory=True)
        except OSError as e:
            self.skipTest(f"この環境ではリンクを作成できません。{e}")
        code, log = self.finish("", "--name", "テロップ_全体", "--no-publish")
        self.assertNotEqual(0, code, log)
        self.assertEqual("手元の成果物", sentinel.read_text(encoding="utf-8"))

    def test_interrupted_backup_cleanup_remains_retryable(self) -> None:
        self.transcription([("kobayashi", .2, 2, "確かめた発話です")])
        code, log = self.finish("")
        self.assertEqual(0, code, log)
        old = paths.previous_location(self.result)
        rename = Path.rename
        rmtree = paths.shutil.rmtree

        def stop_retiring(previous: Path, target: Path) -> Path:
            if previous == old and "_整理_" in target.name:
                raise PermissionError("退避の検証")
            return rename(previous, target)

        def stop_cleanup(path, *args, **kwargs):
            directory = Path(path)
            if directory.name.startswith(old.name + "_整理_"):
                (directory / paths.INFO).unlink()
                raise PermissionError("削除中断の検証")
            return rmtree(path, *args, **kwargs)

        with patch.object(Path, "rename", stop_retiring):
            code, log = self.finish("")
        self.assertEqual(0, code, log)
        self.assertIn("整理を保留", log)
        self.assertTrue(old.exists())
        before = self.fingerprint()
        with patch.object(paths.shutil, "rmtree", stop_cleanup):
            code, log = self.finish("")
        self.assertEqual(0, code, log)
        self.assertIn("整理を保留", log)
        self.assertFalse(old.exists())
        self.assertEqual(before, self.fingerprint())

    def test_name_collision_keeps_the_existing_work_folder(self) -> None:
        a, a_result = paths.locations(self.source)
        paths.write_info(a, paths.source_id(self.source))
        second = self.root / "別の提供元" / "案件確認" / "日本語 素材.mp4"
        b, b_result = paths.locations(second)
        self.assertNotEqual(a, b)
        b.mkdir(parents=True)
        paths.write_info(b, paths.source_id(second))
        a.rename(self.root / "退避済み作業")
        self.assertEqual((b, b_result), paths.locations(second))
        self.assertFalse(a_result.exists())

    def test_a_pause_or_single_number_does_not_exclude_dialogue(self) -> None:
        cues = [Cue(0, 3, ("実家についてお話しします",)), Cue(18, 21, ("①番から始めます",)),
                Cue(22, 45, ("長い説明です",))]
        self.assertEqual(["dialogue"] * len(cues), channel_kinds(cues))

    def test_confirmed_dialogue_can_be_restored(self) -> None:
        cues = [Cue(0, 2, ("実家の話をします",)), Cue(2, 4, ("続けて聞いてください",)),
                Cue(18, 21, ("今度は別の話です",))]
        inferred = channel_kinds(cues)
        self.assertEqual(["highlight", "highlight", "dialogue"], inferred)
        self.assertEqual(["dialogue", "dialogue", "dialogue"], select_cue_kinds(inferred, {1, 2}, set()))

    def test_edited_and_camera_material_are_one_case(self) -> None:
        evidence = {"n": {"v1": [2, 2, 0], "v2": [1, 1, 0], "v3": [3, 3, 0]}}
        videos = {
            "v1": {"key": "video:案件A", "src": "human"},
            "v2": {"key": "video:案件A", "src": "llm"},
            "v3": {"key": "video:案件B", "src": "llm"},
        }
        self.assertEqual((5, 5, 0, 2, True), totals(evidence, videos))
        self.assertEqual(3, len(evidence["n"]))


if __name__ == "__main__":
    unittest.main()
