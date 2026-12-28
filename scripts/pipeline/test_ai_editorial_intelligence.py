import json
import unittest
from types import SimpleNamespace

from scripts.pipeline.ai_editorial_intelligence import (
    build_moment_prompt, build_prompt, discover_candidates, parse_response, _sample,
)

SEGMENTS = [
    {"start":0.0,"end":2.5,"text":"Kali ini kita bandingkan lima kamera Kodak."},
    {"start":2.5,"end":5.0,"text":"Kondisi pertama punya warna yang sangat vintage."},
    {"start":5.0,"end":8.0,"text":"Tapi hasil fotonya berbeda ketika digunakan."},
    {"start":8.0,"end":11.0,"text":"Kita lihat detail gambar dari setiap kamera."},
    {"start":11.0,"end":14.5,"text":"Hasil kamera kedua lebih terang."},
    {"start":15.0,"end":18.0,"text":"Inilah hasil foto dari kamera ketiga."},
    {"start":18.0,"end":21.0,"text":"Warna yang dihasilkan terlihat lebih hangat."},
    {"start":21.0,"end":24.0,"text":"Detail objek masih terlihat jelas."},
    {"start":24.0,"end":27.0,"text":"Menurut saya kamera kedua paling menarik."},
    {"start":27.0,"end":30.0,"text":"Hasil akhirnya punya karakter vintage."},
    {"start":30.0,"end":34.5,"text":"Kalau harus memilih saya pilih kamera kedua."},
]

def payload():
    return {"candidates":[{
        "start_seconds":0.0,"end_seconds":35.0,"category":"HOOK",
        "stages":{
            "hook":{"start_seconds":0.0,"end_seconds":2.5,
                    "text":"Kali ini kita bandingkan lima kamera Kodak.","score":8,
                    "sentence_boundary":True},
            "attention":{"start_seconds":2.5,"end_seconds":14.5,
                         "text":"Kondisi pertama punya warna yang sangat vintage. Tapi hasil fotonya berbeda ketika digunakan. Kita lihat detail gambar dari setiap kamera. Hasil kamera kedua lebih terang.",
                         "score":8,"sentence_boundary":True},
            "reveal":{"start_seconds":15.0,"end_seconds":24.0,
                      "text":"Inilah hasil foto dari kamera ketiga. Warna yang dihasilkan terlihat lebih hangat. Detail objek masih terlihat jelas.",
                      "score":8,"sentence_boundary":True},
            "payoff":{"start_seconds":24.0,"end_seconds":34.5,
                      "text":"Menurut saya kamera kedua paling menarik. Hasil akhirnya punya karakter vintage. Kalau harus memilih saya pilih kamera kedua.",
                      "score":9,"sentence_boundary":True},
        },
        "editorial_score":8.35,"loop_connected":False,
        "reason":"Perbandingan memiliki pembuka, proses evaluasi, hasil dan pilihan akhir."
    }]}

class FakeRouter:
    def __init__(self, content=None, ok=True):
        self.content=json.dumps(content if content is not None else payload(),ensure_ascii=False)
        self.ok=ok
        self.calls=[]
        self.states={}
    def route_call(self,messages):
        self.calls.append(messages)
        return SimpleNamespace(ok=self.ok,content=self.content,reason="provider unavailable")

class EditorialDiscoveryTests(unittest.TestCase):
    def test_editorial_prompt_requires_standalone_context(self):
        prompt = build_prompt(
            [{"start": 0.0, "end": 2.0, "text": "Ini hasilnya bagus."}],
            [], {}, 30.0,
        )
        self.assertIn("Setiap klip wajib berdiri sendiri", prompt)
        self.assertIn("referensi menggantung", prompt)

    def test_product_review_prompt_supports_complete_comparison_mini_arcs(self):
        prompt = build_prompt(
            [{"start": 0.0, "end": 2.0, "text": "Kita bandingkan dua kamera."}],
            [], {"strategy": {"campaign_type": "product_review"}}, 120.0,
        )
        self.assertIn("jangan mensyaratkan konflik dramatis", prompt)
        self.assertIn("mini-arc yang lengkap", prompt)
        self.assertIn("verdict lokal", prompt)

    def test_producer_blueprint_is_advisory_context_not_evidence_or_timestamp_authority(self):
        campaign = {
            "strategy": {
                "producer_blueprint": {
                    "creative_concept": "Perlihatkan perubahan motor secara bertahap",
                    "clips": [{"on_screen_text": "MOTOR INI BERUBAH"}],
                }
            }
        }
        prompt = build_prompt(SEGMENTS, [], campaign, 35.0)
        self.assertIn("Perlihatkan perubahan motor secara bertahap", prompt)
        self.assertIn("bukan bukti sumber", prompt)
        self.assertIn("bukan otoritas timestamp", prompt)

    def test_moment_recovery_treats_producer_blueprint_as_advisory(self):
        campaign = {
            "strategy": {
                "producer_blueprint": {
                    "creative_concept": "Fokus pada reaksi yang terlihat",
                }
            }
        }
        prompt = build_moment_prompt(SEGMENTS, [], campaign, 35.0)
        self.assertIn("Fokus pada reaksi yang terlihat", prompt)
        self.assertIn("bukan bukti atau sumber timestamp", prompt)

    def test_editorial_sampling_preserves_all_segments_up_to_128(self):
        segments = [
            {"start": float(i), "end": float(i + 0.8), "text": f"segmen {i}"}
            for i in range(102)
        ]
        sampled = _sample(segments)
        self.assertEqual(len(sampled), 102)
        self.assertEqual(sampled[-1]["text"], "segmen 101")

    def test_valid_ai_story_becomes_renderer_compatible_candidate(self):
        result=parse_response(json.dumps(payload(),ensure_ascii=False),SEGMENTS,35.0)
        self.assertEqual(result["status"],"success")
        self.assertEqual(len(result["candidates"]),1)
        candidate=result["candidates"][0]
        self.assertEqual(candidate["tipe"],"ai_editorial")
        self.assertEqual(candidate["start_seconds"],0.0)
        self.assertEqual(candidate["end_seconds"],35.0)
        self.assertEqual(candidate["segmen"]["payoff"]["teks"],payload()["candidates"][0]["stages"]["payoff"]["text"])
        self.assertFalse(candidate["ai_verified"])

    def test_ai_can_choose_a_standalone_moment_without_forcing_four_story_stages(self):
        segments=[dict(x) for x in SEGMENTS]
        segments.append({"start":5.0,"end":7.0,"text":"Wah, hasilnya keren banget!"})
        moment={"candidates":[{
            "type":"moment","start_seconds":5.0,"end_seconds":35.0,"category":"HOOK",
            "moment":{"start_seconds":5.0,"end_seconds":7.0,
                      "text":"Wah, hasilnya keren banget!","score":8,
                      "sentence_boundary":True},
            "editorial_score":8,"reason":"reaksi spontan yang kuat",
        }]}
        result=parse_response(json.dumps(moment,ensure_ascii=False),segments,35.0)
        self.assertEqual(len(result["candidates"]),1)
        candidate=result["candidates"][0]
        self.assertEqual(candidate["tipe"],"moment")
        self.assertEqual(list(candidate["segmen"]),["hook"])
        self.assertEqual(candidate["start_seconds"],5.0)
        self.assertEqual(candidate["end_seconds"],35.0)

    def test_ai_can_return_no_candidates_without_fabrication(self):
        result=parse_response('{"candidates":[]}',SEGMENTS,35.0)
        self.assertEqual(result["status"],"success")
        self.assertEqual(result["candidates"],[])
        self.assertEqual(result["candidates_before"],0)

    def test_grounding_tolerates_small_timestamp_boundary_jitter(self):
        segments = [
            {"start": 1.0, "end": 2.0, "text": "Pembuka yang memancing rasa penasaran"},
            {"start": 2.0, "end": 3.0, "text": "lalu hasilnya ternyata berbeda."},
        ]
        from scripts.pipeline.ai_editorial_intelligence import _grounded
        self.assertTrue(_grounded(
            "Pembuka yang memancing rasa penasaran, lalu hasilnya ternyata berbeda",
            segments, 1.25, 2.75,
        ))

    def test_grounding_ignores_punctuation_but_not_word_changes(self):
        from scripts.pipeline.ai_editorial_intelligence import _grounded
        segments = [{"start": 1.0, "end": 4.0, "text": "Hasilnya, ternyata berbeda!"}]
        self.assertTrue(_grounded("Hasilnya ternyata berbeda", segments, 1.0, 4.0))
        self.assertFalse(_grounded("Hasilnya ternyata paling berbeda", segments, 1.0, 4.0))

    def test_grounding_does_not_accept_evidence_outside_timestamp_window(self):
        from scripts.pipeline.ai_editorial_intelligence import _grounded
        segments = [
            {"start": 1.0, "end": 2.0, "text": "Kamera terlihat dari depan"},
            {"start": 8.0, "end": 9.0, "text": "Hasil fotonya sangat tajam"},
        ]
        self.assertFalse(_grounded("Hasil fotonya sangat tajam", segments, 1.0, 2.0))

    def test_rejected_stage_includes_nearby_verbatim_transcript_for_repair(self):
        data = payload()
        data["candidates"][0]["stages"]["payoff"]["text"] = "Kamera kedua adalah pilihan yang paling keren."
        result = parse_response(json.dumps(data, ensure_ascii=False), SEGMENTS, 35.0)
        rejected = result["rejected_candidates"][0]
        self.assertEqual(rejected["rejected_stage"]["name"], "payoff")
        nearby = rejected["rejected_stage"]["nearby_transcript"]
        self.assertTrue(any(
            "Kalau harus memilih saya pilih kamera kedua." in item["text"]
            for item in nearby
        ))

    def test_repair_prompt_includes_actual_transcript_near_invalid_payoff(self):
        invalid = payload()
        invalid["candidates"][0]["stages"]["payoff"]["text"] = "Kamera kedua adalah pilihan yang paling keren."

        class InvalidThenValidRouter(FakeRouter):
            def __init__(self):
                super().__init__()
                self.responses = [
                    SimpleNamespace(ok=True, content=json.dumps(invalid, ensure_ascii=False)),
                    SimpleNamespace(ok=True, content=json.dumps(payload(), ensure_ascii=False)),
                ]
            def route_call(self, messages):
                self.calls.append(messages)
                return self.responses.pop(0)

        router = InvalidThenValidRouter()
        result = discover_candidates(SEGMENTS, [], {}, router, 35.0)
        self.assertEqual(len(result["candidates"]), 1)
        self.assertEqual(result["recovery_attempts"], 2)
        self.assertIn("Kalau harus memilih saya pilih kamera kedua.", router.calls[1][0]["content"])
        self.assertIn("salin kata-kata persis", router.calls[1][0]["content"])

    def test_grounding_tolerates_moderate_whisper_stage_boundary_jitter(self):
        from scripts.pipeline.ai_editorial_intelligence import _grounded
        segments = [{"start": 2.0, "end": 3.0, "text": "Ini adalah bukti yang benar-benar diucapkan."}]
        self.assertTrue(_grounded(
            "Ini adalah bukti yang benar-benar diucapkan.",
            segments, 1.0, 1.5,
        ))

    def test_candidate_window_is_trimmed_to_the_grounded_hook_start(self):
        data = payload()
        data["candidates"][0]["start_seconds"] = 0.0
        data["candidates"][0]["stages"]["hook"]["start_seconds"] = 0.5
        result = parse_response(json.dumps(data, ensure_ascii=False), SEGMENTS, 35.0)
        self.assertEqual(len(result["candidates"]), 1)
        candidate = result["candidates"][0]
        self.assertEqual(candidate["start_seconds"], 0.5)
        self.assertEqual(candidate["end_seconds"], 35.0)
        self.assertAlmostEqual(candidate["duration_seconds"], 34.5)

    def test_overlong_hook_rejection_includes_nearby_verbatim_context(self):
        data = payload()["candidates"][0]
        data["stages"]["hook"]["end_seconds"] = 4.0
        result = parse_response(json.dumps({"candidates": [data]}, ensure_ascii=False), SEGMENTS, 35.0)
        rejected = result["rejected_candidates"][0]
        self.assertIn("hook exceeds the 3-second limit", rejected["reason"])
        self.assertEqual(rejected["rejected_stage"]["name"], "hook")
        self.assertTrue(rejected["rejected_stage"]["nearby_transcript"])
        self.assertIn("Kali ini kita bandingkan lima kamera Kodak.", rejected["rejected_stage"]["nearby_transcript"][0]["text"])

    def test_overlong_hook_repair_prompt_requests_short_verbatim_hook(self):
        invalid = payload()
        invalid["candidates"][0]["stages"]["hook"]["end_seconds"] = 4.0

        class InvalidHookThenValidRouter(FakeRouter):
            def __init__(self):
                super().__init__()
                self.responses = [
                    SimpleNamespace(ok=True, content=json.dumps(invalid, ensure_ascii=False)),
                    SimpleNamespace(ok=True, content=json.dumps(payload(), ensure_ascii=False)),
                ]
            def route_call(self, messages):
                self.calls.append(messages)
                return self.responses.pop(0)

        router = InvalidHookThenValidRouter()
        result = discover_candidates(SEGMENTS, [], {}, router, 35.0)
        self.assertEqual(len(result["candidates"]), 1)
        repair_prompt = router.calls[1][0]["content"]
        self.assertIn("HOOK REPAIR WAJIB", repair_prompt)
        self.assertIn("berdurasi 1-3 detik", repair_prompt)
        self.assertIn("Kali ini kita bandingkan lima kamera Kodak.", repair_prompt)

    def test_rejected_hook_timestamp_is_included_in_repair_context(self):
        from scripts.pipeline.ai_editorial_intelligence import _rejection_context
        data = payload()["candidates"][0]
        data["start_seconds"] = 0.0
        data["stages"]["hook"]["start_seconds"] = 0.5
        context = _rejection_context(
            data, SEGMENTS, "candidate 0 does not start at a valid hook"
        )
        self.assertEqual(context["rejected_stage"]["name"], "hook")
        self.assertTrue(context["rejected_stage"]["nearby_transcript"])

    def test_rejects_unverifiable_transcript_evidence(self):
        data=payload()
        data["candidates"][0]["stages"]["hook"]["text"]="Kamera ini harganya paling murah."
        result=parse_response(json.dumps(data),SEGMENTS,35.0)
        self.assertEqual(result["candidates"],[])
        self.assertIn("verbatim",result["rejected_candidates"][0]["reason"])

    def test_rejects_hook_payoff_below_six(self):
        data=payload()
        data["candidates"][0]["stages"]["payoff"]["score"]=5
        result=parse_response(json.dumps(data),SEGMENTS,35.0)
        self.assertEqual(result["candidates"],[])
        self.assertIn("score below 6",result["rejected_candidates"][0]["reason"])

    def test_rejects_reveal_outside_required_window(self):
        data=payload()
        data["candidates"][0]["end_seconds"]=40.0
        result=parse_response(json.dumps(data),SEGMENTS,40.0)
        self.assertEqual(result["candidates"],[])
        self.assertIn("reveal outside 40-75 percent",result["rejected_candidates"][0]["reason"])

    def test_rejects_payoff_cut_without_breath(self):
        data=payload()
        data["candidates"][0]["end_seconds"]=34.5
        result=parse_response(json.dumps(data),SEGMENTS,35.0)
        self.assertEqual(result["candidates"],[])
        self.assertIn("breathing room",result["rejected_candidates"][0]["reason"])

    def test_rejects_attention_gap_over_two_seconds(self):
        segments=[dict(x) for x in SEGMENTS]
        segments[2]["start"]=8.0
        segments[2]["end"]=11.0
        result=parse_response(json.dumps(payload()),segments,35.0)
        self.assertEqual(result["candidates"],[])
        self.assertIn("gap exceeds 2",result["rejected_candidates"][0]["reason"])

    def test_overlapping_story_candidates_are_deduplicated(self):
        data=payload()
        duplicate=json.loads(json.dumps(data["candidates"][0]))
        duplicate["end_seconds"]=34.0
        duplicate["stages"]["payoff"]["end_seconds"]=33.5
        duplicate["editorial_score"]=8.0
        data["candidates"].append(duplicate)
        result=parse_response(json.dumps(data),SEGMENTS,35.0)
        self.assertEqual(len(result["candidates"]),1)
        self.assertEqual(len(result["rejected_candidates"]),1)
        self.assertIn("overlaps",result["rejected_candidates"][0]["reason"])

    def test_prompt_uses_full_story_visual_and_campaign_context(self):
        prompt=build_prompt(SEGMENTS,[{"timestamp_seconds":15,"description":"close-up camera","action":"kamera dipegang"}],
                            {"strategy":{"campaign_type":"product_review"}},35.0)
        self.assertIn("product_review",prompt)
        self.assertIn("close-up camera",prompt)
        self.assertIn("Payoff",prompt)
        self.assertIn("candidates kosong",prompt)
        self.assertIn("pembuka yang hanya deskriptif",prompt)
        self.assertIn("perbandingan",prompt)

    def test_prompt_includes_bounded_shot_boundaries_as_non_authoritative_context(self):
        boundaries = [
            {"scene_index": 0, "start_seconds": 0.0, "end_seconds": 12.0, "duration_seconds": 12.0},
            {"scene_index": 1, "start_seconds": 12.0, "end_seconds": 35.0, "duration_seconds": 23.0},
        ]
        prompt = build_prompt(SEGMENTS, [], {}, 35.0, shot_boundaries=boundaries)
        decoded = json.loads(prompt[prompt.rfind("{"):]) if False else None
        self.assertIn('"shot_boundaries"', prompt)
        self.assertIn('"end_seconds":12.0', prompt)
        self.assertIn("jangan memaksakan awal/akhir klip tepat pada cut", prompt)

    def test_discovery_calls_router_and_returns_advisory_only(self):
        router=FakeRouter()
        result=discover_candidates(SEGMENTS,[],{"strategy":{"campaign_type":"product_review"}},router,35.0)
        self.assertEqual(result["status"],"success")
        self.assertEqual(len(result["candidates"]),1)
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["drive_write_authorized"])
        self.assertEqual(len(router.calls),1)

    def test_empty_ai_result_gets_one_evidence_bounded_retry(self):
        class EmptyThenValidRouter(FakeRouter):
            def __init__(self):
                super().__init__()
                self.responses = [
                    SimpleNamespace(ok=True, content='{"candidates":[]}'),
                    SimpleNamespace(ok=True, content=json.dumps(payload(), ensure_ascii=False)),
                ]
            def route_call(self, messages):
                self.calls.append(messages)
                return self.responses.pop(0)
        router = EmptyThenValidRouter()
        result = discover_candidates(SEGMENTS, [], {}, router, 35.0)
        self.assertEqual(len(router.calls), 2)
        self.assertEqual(len(result["candidates"]), 1)
        self.assertTrue(result["repair_attempted"])
        self.assertIn("output sebelumnya mengembalikan candidates kosong", result["repair_feedback"])
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["drive_write_authorized"])

    def test_final_recovery_keeps_overlong_hook_evidence_after_empty_retry(self):
        invalid = payload()
        invalid["candidates"][0]["stages"]["hook"]["end_seconds"] = 4.0

        class InvalidThenEmptyThenValidRouter(FakeRouter):
            def __init__(self):
                super().__init__()
                self.responses = [
                    SimpleNamespace(ok=True, content=json.dumps(invalid, ensure_ascii=False)),
                    SimpleNamespace(ok=True, content='{"candidates":[]}'),
                    SimpleNamespace(ok=True, content=json.dumps(payload(), ensure_ascii=False)),
                ]
            def route_call(self, messages):
                self.calls.append(messages)
                return self.responses.pop(0)

        router = InvalidThenEmptyThenValidRouter()
        result = discover_candidates(SEGMENTS, [], {}, router, 35.0)
        self.assertEqual(len(router.calls), 3)
        self.assertEqual(len(result["candidates"]), 1)
        final_prompt = router.calls[2][0]["content"]
        self.assertIn("HOOK REPAIR WAJIB", final_prompt)
        self.assertIn("Kali ini kita bandingkan lima kamera Kodak.", final_prompt)
        self.assertIn("FINAL EDITORIAL RECOVERY", final_prompt)

    def test_empty_editorial_result_gets_final_story_focused_recovery_pass(self):
        class EmptyTwiceThenStoryRouter(FakeRouter):
            def __init__(self):
                super().__init__()
                self.responses = [
                    SimpleNamespace(ok=True, content='{"candidates":[]}'),
                    SimpleNamespace(ok=True, content='{"candidates":[]}'),
                    SimpleNamespace(ok=True, content=json.dumps(payload(), ensure_ascii=False)),
                ]
            def route_call(self, messages):
                self.calls.append(messages)
                return self.responses.pop(0)

        router = EmptyTwiceThenStoryRouter()
        result = discover_candidates(SEGMENTS, [], {"strategy": {"campaign_type": "product_review"}}, router, 35.0)
        self.assertEqual(len(router.calls), 3)
        self.assertEqual(len(result["candidates"]), 1)
        self.assertEqual(result["candidates"][0]["tipe"], "ai_editorial")
        self.assertEqual(result["recovery_attempts"], 3)
        final_prompt = router.calls[2][0]["content"]
        self.assertIn("FINAL EDITORIAL RECOVERY", final_prompt)
        self.assertIn("Prioritaskan STORY mini-arc", final_prompt)
        self.assertIn("verdict lokal", final_prompt)
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["drive_write_authorized"])


    def test_empty_product_review_uses_grounded_story_pending_ai_verification(self):
        segments = [
            {"start": 6.26, "end": 11.06, "text": "10 orang yang ada di belakang akan menentukan kamera Kodak Fix Pro mana yang hasil fotonya paling vintage"},
            {"start": 11.06, "end": 15.94, "text": "Menurut gue, Kodak yang ini bisa ngehasilin paling vintage"},
            {"start": 15.94, "end": 20.90, "text": "Tapi itu menurut pendapat gue, mereka akan lihat hasil fotonya dan menentukan mana yang paling bisa menghasilkan foto vintage"},
            {"start": 20.90, "end": 25.02, "text": "Kamera Kodak pertama adalah Kodak Fix Pro FZ55"},
            {"start": 25.02, "end": 28.36, "text": "Ini udah 16MP, optical zoom 5x"},
            {"start": 28.36, "end": 31.70, "text": "Baterainya rechargeable, biasa untuk daily photography sama candid"},
            {"start": 31.70, "end": 33.24, "text": "Ini hasil fotonya ya, kita lihat ya"},
            {"start": 33.24, "end": 34.48, "text": "Satu, nantiin"},
            {"start": 34.48, "end": 36.16, "text": "Dua"},
            {"start": 36.16, "end": 39.06, "text": "Yang ini ada minimalis-minimalis mau wedding"},
            {"start": 39.06, "end": 40.82, "text": "Warna gue suka"},
            {"start": 40.82, "end": 44.62, "text": "Menurut gue yang gedung lagi"},
            {"start": 44.62, "end": 49.78, "text": "Karena yang bikin ngedukung tuh gedung-gedungnya kan bukan kayak gedung-gedung yang sekarang"},
            {"start": 49.78, "end": 53.18, "text": "Maksudnya kayak full kaca and stuff, itu kayak masih banyak kaca yang biru-biru"},
            {"start": 53.18, "end": 55.98, "text": "Tonenya juga ngedukung sih, agak kuning-kuning yellowish"},
            {"start": 55.98, "end": 56.48, "text": "Hiu kuningnya"},
        ]

        class AlwaysEmptyRouter(FakeRouter):
            def __init__(self):
                super().__init__()
                self.responses = [
                    SimpleNamespace(ok=True, content='{"candidates":[]}'),
                    SimpleNamespace(ok=True, content='{"candidates":[]}'),
                    SimpleNamespace(ok=True, content='{"candidates":[]}'),
                ]
            def route_call(self, messages):
                self.calls.append(messages)
                return self.responses.pop(0)

        result = discover_candidates(
            segments, [], {"strategy": {"campaign_type": "product_review"}},
            AlwaysEmptyRouter(), 216.8,
        )
        self.assertEqual(len(result["candidates"]), 1)
        candidate = result["candidates"][0]
        self.assertEqual(candidate["tipe"], "ai_editorial")
        self.assertLessEqual(candidate["segmen"]["hook"]["end"] - candidate["segmen"]["hook"]["start"], 3.0)
        self.assertIn("kamera Kodak Fix Pro mana yang hasil fotonya paling vintage", candidate["segmen"]["hook"]["teks"])
        self.assertIn("Tonenya juga ngedukung", candidate["segmen"]["payoff"]["teks"])
        self.assertFalse(result["ai_verified"])
        self.assertTrue(result["fallback_used"])
        self.assertIn("pending_ai_verification", result["fallback_reason"])
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["drive_write_authorized"])

    def test_product_review_prefers_comparison_challenge_when_later_demo_also_exists(self):
        segments = [
            {"start": 6.26, "end": 11.06, "text": "10 orang yang ada di belakang akan menentukan kamera Kodak Fix Pro mana yang hasil fotonya paling vintage"},
            {"start": 11.06, "end": 15.94, "text": "Menurut gue, Kodak yang ini bisa ngehasilin paling vintage"},
            {"start": 15.94, "end": 20.90, "text": "Tapi itu menurut pendapat gue, mereka akan lihat hasil fotonya dan menentukan mana yang paling bisa menghasilkan foto vintage"},
            {"start": 20.90, "end": 25.02, "text": "Kamera Kodak pertama adalah Kodak Fix Pro FZ55"},
            {"start": 25.02, "end": 28.36, "text": "Ini udah 16MP, optical zoom 5x"},
            {"start": 28.36, "end": 31.70, "text": "Baterainya rechargeable, biasanya untuk daily photography sama Candid"},
            {"start": 31.70, "end": 33.24, "text": "Ini hasil fotonya ya, kita lihat ya"},
            {"start": 33.24, "end": 34.48, "text": "Satu, nantiin"},
            {"start": 34.48, "end": 36.16, "text": "Dua"},
            {"start": 36.16, "end": 39.06, "text": "Yang ini ada minimalis-minimalis mau wedding"},
            {"start": 39.06, "end": 40.82, "text": "Warna gue suka"},
            {"start": 40.82, "end": 44.62, "text": "Menurut gue yang gedung lagi"},
            {"start": 44.62, "end": 49.78, "text": "Karena yang bikin ngedukung tuh gedung-gedungnya kan bukan kayak gedung-gedung yang sekarang"},
            {"start": 49.78, "end": 53.18, "text": "Maksudnya kayak full kaca and stuff, itu kayak masih banyak kaca yang biru-biru"},
            {"start": 53.18, "end": 55.98, "text": "Tonenya juga ngedukung sih, agak kuning-kuning yellowish"},
            {"start": 61.76, "end": 66.02, "text": "Sekarang kamera kedua ya"},
            {"start": 66.02, "end": 67.96, "text": "Kodak Pix Pro P1"},
            {"start": 67.96, "end": 71.88, "text": "Ini dia udah waterproof, shockproof, layarnya bisa di-flip temen-temen"},
            {"start": 71.88, "end": 74.40, "text": "Sedap"},
            {"start": 74.40, "end": 75.38, "text": "Dan ring light"},
            {"start": 75.38, "end": 78.90, "text": "Cocok buat traveling sama adventure, cocok sih ya buat traveling ya"},
            {"start": 78.90, "end": 79.94, "text": "Coba kita hasil fotonya"},
            {"start": 79.94, "end": 82.00, "text": "Wih, dia sih kena di ombak ya"},
            {"start": 82.00, "end": 83.14, "text": "Kena di Jepang"},
            {"start": 83.14, "end": 86.44, "text": "Tapi kalau foto alam sih, dia juara sih ya"},
            {"start": 86.44, "end": 87.38, "text": "Foto alam juara"},
            {"start": 87.38, "end": 91.94, "text": "Ini di dalam ruangan, kesepiannya sih berasa dia"},
            {"start": 91.94, "end": 93.40, "text": "Abis putus"},
        ]

        class AlwaysEmptyRouter(FakeRouter):
            def __init__(self):
                super().__init__()
                self.responses = [
                    SimpleNamespace(ok=True, content='{"candidates":[]}'),
                    SimpleNamespace(ok=True, content='{"candidates":[]}'),
                    SimpleNamespace(ok=True, content='{"candidates":[]}'),
                ]
            def route_call(self, messages):
                self.calls.append(messages)
                return self.responses.pop(0)

        result = discover_candidates(
            segments, [], {"strategy": {"campaign_type": "product_review"}},
            AlwaysEmptyRouter(), 216.8,
        )
        self.assertEqual(len(result["candidates"]), 1)
        candidate = result["candidates"][0]
        self.assertLess(candidate["start_seconds"], 10.0)
        self.assertIn("kamera Kodak Fix Pro mana yang hasil fotonya paling vintage", candidate["segmen"]["hook"]["teks"])
        self.assertIn("Tonenya juga ngedukung", candidate["segmen"]["payoff"]["teks"])
        self.assertNotEqual(candidate["segmen"]["hook"]["teks"], "Kodak Pix Pro P1")
        self.assertFalse(result["ai_verified"])
        self.assertTrue(result["fallback_used"])
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["drive_write_authorized"])

    def test_grounded_product_review_fallback_survives_provider_exhaustion(self):
        segments = [
            {"start": 6.26, "end": 11.06, "text": "10 orang yang ada di belakang akan menentukan kamera Kodak Fix Pro mana yang hasil fotonya paling vintage"},
            {"start": 11.06, "end": 15.94, "text": "Menurut gue, Kodak yang ini bisa ngehasilin paling vintage"},
            {"start": 15.94, "end": 20.90, "text": "Tapi itu menurut pendapat gue, mereka akan lihat hasil fotonya dan menentukan mana yang paling bisa menghasilkan foto vintage"},
            {"start": 20.90, "end": 25.02, "text": "Kamera Kodak pertama adalah Kodak Fix Pro FZ55"},
            {"start": 25.02, "end": 28.36, "text": "Ini udah 16MP, optical zoom 5x"},
            {"start": 28.36, "end": 31.70, "text": "Baterainya rechargeable, biasa untuk daily photography sama candid"},
            {"start": 31.70, "end": 33.24, "text": "Ini hasil fotonya ya, kita lihat ya"},
            {"start": 33.24, "end": 34.48, "text": "Satu, nantiin"},
            {"start": 34.48, "end": 36.16, "text": "Dua"},
            {"start": 36.16, "end": 39.06, "text": "Yang ini ada minimalis-minimalis mau wedding"},
            {"start": 39.06, "end": 40.82, "text": "Warna gue suka"},
            {"start": 40.82, "end": 44.62, "text": "Menurut gue yang gedung lagi"},
            {"start": 44.62, "end": 49.78, "text": "Karena yang bikin ngedukung tuh gedung-gedungnya kan bukan kayak gedung-gedung yang sekarang"},
            {"start": 49.78, "end": 53.18, "text": "Maksudnya kayak full kaca and stuff, itu kayak masih banyak kaca yang biru-biru"},
            {"start": 53.18, "end": 55.98, "text": "Tonenya juga ngedukung sih, agak kuning-kuning yellowish"},
            {"start": 55.98, "end": 56.48, "text": "Hiu kuningnya"},
        ]

        class EmptyThenProviderExhaustedRouter(FakeRouter):
            def __init__(self):
                super().__init__()
                self.calls_made = 0
            def route_call(self, messages):
                self.calls.append(messages)
                self.calls_made += 1
                if self.calls_made == 1:
                    return SimpleNamespace(ok=True, content='{"candidates":[]}')
                return SimpleNamespace(ok=False, reason="provider_exhausted")

        result = discover_candidates(
            segments, [], {"strategy": {"campaign_type": "product_review"}},
            EmptyThenProviderExhaustedRouter(), 216.8,
        )
        self.assertEqual(len(result["candidates"]), 1)
        self.assertFalse(result["ai_verified"])
        self.assertTrue(result["fallback_used"])
        self.assertIn("provider_exhausted", result["fallback_reason"])
        self.assertLessEqual(
            result["candidates"][0]["segmen"]["hook"]["end"]
            - result["candidates"][0]["segmen"]["hook"]["start"],
            3.0,
        )
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["drive_write_authorized"])

    def test_overlong_product_review_hook_is_repaired_from_verbatim_model_name_segment(self):
        segments = [
            {"start": 0.0, "end": 2.0, "text": "Sekarang kamera kedua ya"},
            {"start": 2.0, "end": 4.0, "text": "Kodak Pix Pro P1"},
            {"start": 4.0, "end": 7.0, "text": "Ini dia udah waterproof, shockproof, layarnya bisa di-flip temen-temen"},
            {"start": 7.0, "end": 16.0, "text": "Cocok buat traveling sama adventure, cocok sih ya buat traveling ya Coba kita hasil fotonya"},
            {"start": 16.0, "end": 26.0, "text": "Wih, dia sih kena di ombak ya Kena di Jepang"},
            {"start": 26.0, "end": 30.0, "text": "Tapi kalau foto alam sih, dia juara sih ya Foto alam juara"},
            {"start": 30.0, "end": 31.0, "text": "Selesai"},
        ]
        raw = {
            "type": "story",
            "start_seconds": 0.0,
            "end_seconds": 31.0,
            "category": "HOOK",
            "stages": {
                "hook": {
                    "start_seconds": 0.0, "end_seconds": 4.0,
                    "text": "Sekarang kamera kedua ya Kodak Pix Pro P1",
                    "score": 8.0, "sentence_boundary": True,
                },
                "attention": {
                    "start_seconds": 4.0, "end_seconds": 16.0,
                    "text": "Ini dia udah waterproof, shockproof, layarnya bisa di-flip temen-temen Cocok buat traveling sama adventure, cocok sih ya buat traveling ya Coba kita hasil fotonya",
                    "score": 8.0, "sentence_boundary": True,
                },
                "reveal": {
                    "start_seconds": 16.0, "end_seconds": 26.0,
                    "text": "Wih, dia sih kena di ombak ya Kena di Jepang",
                    "score": 8.0, "sentence_boundary": True,
                },
                "payoff": {
                    "start_seconds": 26.0, "end_seconds": 30.0,
                    "text": "Tapi kalau foto alam sih, dia juara sih ya Foto alam juara",
                    "score": 8.0, "sentence_boundary": True,
                },
            },
            "editorial_score": 8.0,
            "loop_connected": False,
            "reason": "Fitur kamera diikuti contoh hasil foto dan penilaian foto alam.",
        }

        class OverlongThenEmptyRouter(FakeRouter):
            def __init__(self):
                super().__init__()
                self.responses = [
                    SimpleNamespace(ok=True, content=json.dumps({"candidates": [raw]}, ensure_ascii=False)),
                    SimpleNamespace(ok=True, content='{"candidates":[]}'),
                    SimpleNamespace(ok=True, content='{"candidates":[]}'),
                ]
            def route_call(self, messages):
                self.calls.append(messages)
                return self.responses.pop(0)

        result = discover_candidates(
            segments, [], {"strategy": {"campaign_type": "product_review"}},
            OverlongThenEmptyRouter(), 31.0,
        )
        self.assertEqual(len(result["candidates"]), 1)
        candidate = result["candidates"][0]
        self.assertEqual(candidate["start_seconds"], 2.0)
        self.assertEqual(candidate["segmen"]["hook"]["teks"], "Kodak Pix Pro P1")
        self.assertLessEqual(candidate["segmen"]["hook"]["end"] - candidate["segmen"]["hook"]["start"], 3.0)
        self.assertIn("foto alam", candidate["segmen"]["payoff"]["teks"])
        self.assertFalse(result["ai_verified"])
        self.assertTrue(result["fallback_used"])
        self.assertIn("overlong_ai_hook_repaired", result["fallback_reason"])
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["drive_write_authorized"])

    def test_empty_product_review_prefers_single_camera_feature_demo_verdict_arc(self):
        segments = [
            {"start": 60.44, "end": 61.76, "text": "Satu, dua"},
            {"start": 61.76, "end": 66.02, "text": "Sekarang kamera kedua ya"},
            {"start": 66.02, "end": 67.98, "text": "Kodak Pix Pro P1"},
            {"start": 67.98, "end": 71.88, "text": "Ini dia udah waterproof, shockproof, layarnya bisa di-flip temen-temen"},
            {"start": 71.88, "end": 74.40, "text": "Sedap"},
            {"start": 74.40, "end": 75.38, "text": "Dan ring light"},
            {"start": 75.38, "end": 78.90, "text": "Cocok buat traveling sama adventure, cocok sih ya buat traveling ya"},
            {"start": 78.90, "end": 79.94, "text": "Coba kita hasil fotonya"},
            {"start": 79.94, "end": 82.00, "text": "Wih, dia sih kena di ombak ya"},
            {"start": 82.00, "end": 83.14, "text": "Kena di Jepang"},
            {"start": 83.14, "end": 86.44, "text": "Tapi kalau foto alam sih, dia juara sih ya"},
            {"start": 86.44, "end": 87.38, "text": "Foto alam juara"},
            {"start": 87.38, "end": 91.94, "text": "Ini di dalam ruangan, kesepiannya sih berasa dia"},
            {"start": 91.94, "end": 93.40, "text": "Abis putus"},
        ]

        class AlwaysEmptyRouter(FakeRouter):
            def __init__(self):
                super().__init__()
                self.responses = [
                    SimpleNamespace(ok=True, content='{"candidates":[]}'),
                    SimpleNamespace(ok=True, content='{"candidates":[]}'),
                    SimpleNamespace(ok=True, content='{"candidates":[]}'),
                ]
            def route_call(self, messages):
                self.calls.append(messages)
                return self.responses.pop(0)

        result = discover_candidates(
            segments, [], {"strategy": {"campaign_type": "product_review"}},
            AlwaysEmptyRouter(), 216.8,
        )
        self.assertEqual(len(result["candidates"]), 1)
        candidate = result["candidates"][0]
        self.assertEqual(candidate["start_seconds"], 66.02)
        self.assertEqual(candidate["segmen"]["hook"]["teks"], "Kodak Pix Pro P1")
        self.assertIn("waterproof", candidate["segmen"]["attention"]["teks"])
        self.assertIn("ombak", candidate["segmen"]["reveal"]["teks"])
        self.assertIn("Abis putus", candidate["segmen"]["payoff"]["teks"])
        self.assertGreaterEqual(candidate["duration_seconds"], 25.0)
        self.assertGreaterEqual(
            (candidate["segmen"]["reveal"]["start"] - candidate["start_seconds"])
            / candidate["duration_seconds"],
            0.40,
        )
        self.assertFalse(result["ai_verified"])
        self.assertTrue(result["fallback_used"])
        self.assertIn("pending_ai_verification", result["fallback_reason"])
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["drive_write_authorized"])

    def test_provider_failure_fails_closed(self):
        result=discover_candidates(SEGMENTS,[],{},FakeRouter(ok=False),35.0)
        self.assertEqual(result["status"],"unavailable")
        self.assertEqual(result["candidates"],[])
        self.assertFalse(result["ai_verified"])

    def test_no_router_never_uses_heuristic_fallback(self):
        result=discover_candidates(SEGMENTS,[],{},None,35.0)
        self.assertEqual(result["fallback_reason"],"no_router_provided")
        self.assertEqual(result["candidates"],[])

    def test_partial_editorial_result_triggers_recovery_and_preserves_valid_candidates(self):
        first = payload()["candidates"][0]
        rejected = json.loads(json.dumps(first))
        rejected["stages"]["hook"]["text"] = "Kutipan yang tidak pernah diucapkan"
        second = json.loads(json.dumps(first))
        for field in ("start_seconds", "end_seconds"):
            second[field] += 40.0
        for stage in second["stages"].values():
            stage["start_seconds"] += 40.0
            stage["end_seconds"] += 40.0

        segments = SEGMENTS + [
            {**item, "start": item["start"] + 40.0, "end": item["end"] + 40.0}
            for item in SEGMENTS
        ]

        class PartialThenAdditionalRouter(FakeRouter):
            def __init__(self):
                super().__init__()
                self.responses = [
                    SimpleNamespace(ok=True, content=json.dumps({"candidates": [first, rejected]})),
                    SimpleNamespace(ok=True, content=json.dumps({"candidates": [second]})),
                    SimpleNamespace(ok=True, content='{"candidates":[]}'),
                ]

            def route_call(self, messages):
                self.calls.append(messages)
                return self.responses.pop(0)

        router = PartialThenAdditionalRouter()
        result = discover_candidates(
            segments, [], {"strategy": {"campaign_type": "general"}},
            router, 80.0,
        )
        self.assertEqual(len(router.calls), 3)
        self.assertEqual(len(result["candidates"]), 2)
        self.assertEqual(
            [item["start_seconds"] for item in result["candidates"]],
            [0.0, 40.0],
        )
        self.assertIn("kandidat valid", router.calls[1][0]["content"])

if __name__=="__main__":
    unittest.main()
