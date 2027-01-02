"""해외 속보 알림(terminal/breaking.py): 큰일만 고르고, 매일 이어지는 소식·작은 사건은 알리지 않는가. 네트워크 없이 돈다."""
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from terminal import breaking as B
from terminal.sources import KST

NOW = datetime(2027, 1, 3, 2, 0, tzinfo=KST)
# 2027-01-02 이란 공습 때 실제로 나온 제목들
IRAN = [("BBC", "What we know about US and Israel's latest strikes on Iran"), ("The Guardian", "US and Israel launch airstrikes against Iran as Trump reignites conflict"),
        ("CNBC", "Trump says the U.S. has launched new airstrikes against Iran, as Tehran retaliates"),
        ("Al Jazeera", "Deadly strikes hit Iraq amid renewed US-Israeli attacks on Iran"), ("Euronews", "US and Israel launch strikes against Iran as war resumes across region"),
        ("NPR", "Trump holds news conference on renewed attacks on Iran"), ("France 24", "Middle East: Airspace over Iran empties out after US-Israeli strikes")]
GEMINI = [("Al Jazeera", "Google says hackers stole code from Gemini AI models"), ("CNBC", "Hackers steal code for two Gemini AI models in cyberattack on Google"),
          ("Reuters", "Google says hacker stole code of two Gemini AI models in data breach")]


def items(rows, hours=2.0, day=0):
    return [{"source": s, "title": t + (f" ({day})" if day else ""), "summary": None, "link": f"https://example.org/{day}/{i}",
             "published": NOW - timedelta(hours=hours + i / 10, days=day)} for i, (s, t) in enumerate(rows)]


def found(*groups):
    return B.clusters(B.merge([], [x for g in groups for x in g], NOW), NOW)


def decide(*groups, data=None, now=NOW):
    data = data or {}
    return B.decide({**data, "pool": B.merge(data.get("pool", []), [x for g in groups for x in g], now)}, now)


class PickTest(unittest.TestCase):
    def test_one_event_by_many_outlets_becomes_one_candidate(self):
        got = found(items(IRAN))
        self.assertEqual([(c["key"], c["n"]) for c in got], [("war.strike:iran", 7)])  # 이스라엘·이라크로 다시 세지 않는다
        self.assertNotIn("What we know", got[0]["rows"][0]["title"])                  # 풀어 쓴 글은 대표 기사로 삼지 않는다
        self.assertEqual(found(items(IRAN[:4])), [])                                    # 네 곳으로는 모자라다
        self.assertEqual(found(items([("BBC", t) for _, t in IRAN])), [])               # 한 언론사가 여러 번 쓴 것은 하나

    def test_words_that_only_look_like_big_news_are_left_out(self):
        for title in ("Iran football coach has heart attack", "Rail workers strike in France", "UK nurses' union to strike over pay", "Shark attack in Mexico",
                      "Liverpool FC issues warning to fans after data breach", "Mark Cuban swears by this negotiation hack", "Yen steady against dollar",
                      "Japan's Nikkei sees best day since October 2008", "Turkey earthquake kills 12", "Warren Buffett steps down as Berkshire CEO", "India and China agree trade deal"):
            self.assertEqual(B.keys(title), set(), title)
        for title, key in (("Russia invades Ukraine", "war.invade:ukraine"), ("Iran closes Strait of Hormuz", "war.strait:hormuz"), ("US and Iran agree ceasefire", "war.peace:iran"),
                           ("Investors are unwinding the yen carry trade", "finance.carry:"), ("Global stock sell-off deepens", "finance.crash:"),
                           ("Nvidia sheds almost $600 billion, biggest one-day loss in U.S. history", "finance.crash:"), ("Silicon Valley Bank collapses after bank run", "finance.bank:"),
                           ("Anthropic warns of AI-driven hacking campaign linked to China", "cyber.hack:ai"), ("Major IT outage hits banks and airlines worldwide", "cyber.outage:"),
                           ("Hackers steal $1.5bn from crypto exchange in 'biggest digital heist ever'", "cyber.hack:digital"), ("Trump announces sweeping tariffs on China", "trade.act:china"),
                           ("Powerful earthquake hits Taiwan", "disaster.quake:taiwan"), ("Iran's supreme leader Khamenei killed in strike", "leader.out:iran")):
            self.assertIn(key, B.keys(title), title)

    def test_strikes_by_workers_are_not_attacks_but_bombed_ports_and_peace_deals_count(self):
        for title in ("Rail strikes hit UK", "Port workers strike in Canada", "Train drivers' strike cripples Germany", "General strike in Argentina and Mexico", "Hunger strike in Turkey prison",
                      "UK doctors begin strike", "Hamas and Israel strike a hostage deal", "Italy film about war attacks critics"):
            self.assertEqual(B.keys(title), set(), title)
        for title, key in (("Russia hits Odesa port in massive missile strikes on Ukraine", "war.strike:ukraine"), ("Israel and Hamas strike deal to end Gaza war", "war.peace:israel"),
                           ("Israeli strikes deal blow to Iran's nuclear programme", "war.strike:iran"), ("European Union condemns Russian strikes on Ukraine", "war.strike:ukraine"),
                           ("Israeli strikes kill aid workers in Gaza", "war.strike:gaza")):
            self.assertIn(key, B.keys(title), title)

    def test_leader_news_is_about_the_leader_not_just_a_title_with_a_name(self):
        for title in ("Iran fires missiles at Israel, Trump says", "Trump says 30 killed in Iran strikes", "Iran shot down US drone, Trump says", "Trump fires top US general in unprecedented Pentagon shakeup",
                      "Firefighter killed at Trump rally honored", "Albania's prime minister vows not to resign over protests", "Democrats vow to impeach Trump", "Man jailed over plot to kill Trump"):
            self.assertFalse([k for k in B.keys(title) if k.startswith("leader")], title)
        for title, key in (("Trump fires Fed Chair Powell", "leader.out:trump"), ("Japan's Prime Minister Shigeru Ishiba to step down", "leader.out:japan"), ("US captures Venezuela's president Maduro", "leader.out:venezuela"),
                           ("Iran's President Ebrahim Raisi confirmed dead in helicopter crash", "leader.out:iran"), ("South Korea's parliament impeaches President Yoon", "leader.out:skorea"),
                           ("Trump shot at rally in assassination attempt", "leader.out:trump")):
            self.assertIn(key, B.keys(title), title)

    def test_hacks_count_only_the_same_target_and_need_general_outlets(self):
        self.assertEqual([c["n"] for c in found(items(GEMINI))], [3])
        small = [("BleepingComputer", "Hackers breach AI startup Foo"), ("BBC", "Bank customers warned after cyberattack on Bar"), ("SCMP", "Foodpanda data breach hits payments")]
        self.assertEqual(found(items(small)), [])      # 서로 다른 작은 사건
        niche = [("BleepingComputer", "Microsoft Exchange zero-day exploited"), ("The Hacker News", "New Microsoft Exchange zero-day under attack"), ("TechCrunch", "Microsoft Exchange zero-day hits firms")]
        self.assertEqual(found(items(niche)), [])      # 기술 매체끼리만 쓴 것

    def test_story_that_was_just_as_loud_before_is_not_news(self):
        """며칠째 이어지는 전쟁은 매일 비슷하게 나온다. 그 사이 새로 터진 일(구글 해킹)은 매일 나오는 'AI 해킹'에 묻히지 않는다."""
        daily = [x for d in (1, 2, 3) for x in items(IRAN * 2, day=d)]
        for x, n in zip(daily, range(len(daily))):
            x["title"] += f" {n}"
        quiet, loud = found(items(IRAN)), found(items(IRAN), daily)
        self.assertEqual((quiet[0]["before"], loud[0]["before"]), (0, 14))
        self.assertTrue(B.sudden(quiet[0], B.RULE_RATIO))
        self.assertFalse(B.sudden(loud[0], B.ASK_RATIO))
        ai = [x for d in (1, 2, 3) for x in items([(s, f"AI hack story {d}{i} hits bank") for i, s in enumerate(["BBC", "CNBC", "Reuters", "AP", "NPR"])], day=d)]
        self.assertNotEqual(found(items(GEMINI), ai)[0]["key"], "cyber.hack:ai")

    def test_pool_drops_old_future_and_unsafe_rows(self):
        rows = items(IRAN[:1]) + items(IRAN[1:2], day=5)
        future = {**rows[0], "title": "US strikes Iran", "published": NOW + timedelta(hours=1)}
        unsafe = {**rows[0], "title": "Israel strikes Iran", "link": "javascript:alert(1)"}
        mixed = {**rows[0], "title": "Russia strikes Ukraine", "source": "Google News"}  # 어느 언론사인지 모르는 것
        pool = B.merge([], [*rows, rows[0], future, unsafe, mixed, {"title": "US strikes Iran"}], NOW)
        self.assertEqual([x["title"] for x in pool], [IRAN[0][1]])
        self.assertEqual(B.merge(pool, rows, NOW + timedelta(hours=1)), pool)  # 다시 받아도 그대로


class DecideTest(unittest.TestCase):
    def setUp(self):
        for p in (patch.object(B.ai, "enabled", return_value=False),):
            p.start()
            self.addCleanup(p.stop)

    def test_without_ai_only_the_loudest_events_ring_once_a_day(self):
        data = decide(items(IRAN))
        (a,) = data["alerts"]
        self.assertEqual((a["kind"], a["outlets"], a["title_ko"], a["by"]), ("war", 7, None, "rules"))
        self.assertIn(a["title"], [t for _, t in IRAN])  # 원문 제목 그대로
        self.assertEqual(len({a["source"], *(x["source"] for x in a["also"])}), 5)
        self.assertEqual(decide(items(IRAN[:5]))["alerts"], [])  # 다섯 곳은 AI가 있을 때만
        # 네 시간 뒤 같은 일을 여러 곳이 또 써도 다시 울리지 않고, 쓴 곳의 수만 맞춘다
        later = NOW + timedelta(hours=4)
        more = [{**x, "title": x["title"] + " again", "link": x["link"] + "b", "published": later - timedelta(minutes=5)} for x in items([*IRAN, ("DW", "US strikes Iran")])]
        data = decide(more, data=data, now=later)
        self.assertEqual([x["outlets"] for x in data["alerts"]], [8])
        self.assertEqual(decide(data=data, now=NOW + timedelta(days=3))["alerts"], [])  # 이틀이 지나면 사라진다

    def test_a_story_that_spreads_slowly_rings_once_it_is_loud_enough(self):
        """10분마다 한 곳씩 늘어도 놓치지 않는다: 모자랐던 때를 '이미 본 것'으로 적어 두지 않는다."""
        data, rang = {}, []
        for k in (5, 6, 7):
            data = decide(items(IRAN[:k]), data=data, now=NOW + timedelta(minutes=10 * (k - 5)))
            rang.append(len(data["alerts"]))
        self.assertEqual(rang, [0, 1, 1])

    def test_one_event_seen_from_two_sides_rings_once(self):
        """공습으로 지도자가 숨지면 전쟁이자 정치 격변이지만 같은 기사들이라 알림은 하나."""
        rows = items([(s, f"Khamenei killed in Israeli strike on Iran, report {i}") for i, (s, _) in enumerate(IRAN)])
        self.assertEqual({c["kind"] for c in found(rows)}, {"war", "leader"})
        data = decide(rows)
        self.assertEqual(len(data["alerts"]), 1)
        self.assertEqual(len(decide(data=data, now=NOW + timedelta(minutes=10))["alerts"]), 1)  # 다음 번에도

    def test_daily_cap(self):
        names = [s for s, _ in IRAN]
        rows = [x for i, place in enumerate(("Iran", "Taiwan", "Russia", "Cuba", "Syria", "Poland", "Yemen")) for x in items([(s, f"US launches airstrikes on {place} {i}") for s in names], hours=1 + i / 100)]
        for n, x in enumerate(rows):
            x["link"] += f"-{n}"
        self.assertEqual(len(decide(rows)["alerts"]), B.DAY_MAX)


class AskTest(unittest.TestCase):
    def setUp(self):
        self.prompts = []
        p = patch.object(B.ai, "enabled", return_value=True)
        p.start()
        self.addCleanup(p.stop)

    def reply(self, **pick):
        def structured(prompt, schema):
            self.prompts.append(prompt)
            return schema(picks=[{"event": "A", "alert": True, "article": 1, "title_ko": "미국·이스라엘, 이란 공습", "summary_ko": "", **pick}])
        return patch.object(B.ai, "structured", side_effect=structured)

    def test_ai_confirms_translates_and_is_not_asked_again_for_the_same_articles(self):
        with self.reply(article=3, summary_ko="이란 전역을 다시 공습했습니다."):
            data = decide(items(IRAN[:5]))
            (a,) = data["alerts"]
            self.assertEqual((a["title_ko"], a["summary_ko"], a["by"]), ("미국·이스라엘, 이란 공습", "이란 전역을 다시 공습했습니다.", "ai"))
            prompt = self.prompts[0]
            self.assertIn(f"  3. 01-02 ", prompt)
            self.assertIn(a["title"], prompt.split("  3. ")[1].split("\n")[0])  # AI가 고른 기사가 원문 링크가 된다
            self.assertIn("언론사 5곳", prompt)
            data = decide(data=data, now=NOW + timedelta(hours=7))  # 새 기사가 없으면 시간이 지나도 묻지 않는다
            self.assertEqual(len(self.prompts), 1)
            later = NOW + timedelta(hours=7)
            fresh = [{**x, "title": "New: " + x["title"], "link": x["link"] + "b", "published": later - timedelta(minutes=9)} for x in items(IRAN[:5])]
            decide(fresh, data=data, now=later)
        self.assertEqual(len(self.prompts), 2)
        self.assertIn("01-03 02:00 미국·이스라엘, 이란 공습", self.prompts[1])  # 이미 보낸 알림을 알려 준다

    def test_two_sides_of_the_same_target_ring_once_even_when_ai_says_yes_to_both(self):
        names = [s for s, _ in IRAN]
        rows = items([(s, f"US launches airstrikes on Iran {i}") for i, s in enumerate(names[:6])]) + [{**x, "link": x["link"] + "n"} for x in items([(s, f"US seizes Iran nuclear sites {i}") for i, s in enumerate(names[:5])])]

        def both(prompt, schema):
            self.prompts.append(prompt)
            return schema(picks=[{"event": e, "alert": True, "article": 0, "title_ko": "이란", "summary_ko": ""} for e in "AB"])
        with patch.object(B.ai, "structured", side_effect=both):
            data = decide(rows)
            self.assertIn("[B]", self.prompts[0])
            self.assertEqual([a["key"] for a in data["alerts"]], ["war.strike:iran"])
            decide(data=data, now=NOW + timedelta(minutes=10))
        self.assertEqual(len(self.prompts), 1)  # 미룬 것을 10분마다 다시 묻지도 않는다

    def test_event_that_meets_a_full_day_waits_for_a_free_slot(self):
        """하루 다섯 건을 다 쓴 사이에 온 큰일: 그동안은 AI에 묻지 않고, 자리가 나면 바로 알린다."""
        old = [{"id": str(i), "key": f"trade.act:x{i}", "kind": "trade", "at": (NOW - timedelta(hours=23, minutes=50)).isoformat(), "title": "t", "outlets": 5} for i in range(B.DAY_MAX)]
        with self.reply():
            data = decide(items(IRAN), data={"alerts": old})
            self.assertEqual((len(data["alerts"]), len(self.prompts), data["judged"]), (B.DAY_MAX, 0, {}))
            data = decide(data=data, now=NOW + timedelta(minutes=20))
        self.assertEqual(([a["key"] for a in data["alerts"]][-1], len(self.prompts)), ("war.strike:iran", 1))

    def test_ai_can_turn_a_candidate_down_and_looks_again_when_it_grows(self):
        with self.reply(alert=False):
            data = decide(items(IRAN[:5]))
            self.assertEqual(data["alerts"], [])
            soon = NOW + timedelta(minutes=10)
            data = decide(data=data, now=soon)
            self.assertEqual(len(self.prompts), 1)
        with self.reply():
            extra = [{**x, "link": x["link"] + "c"} for x in items([*IRAN[5:], ("DW", "US strikes Iran")])]
            data = decide(extra, data=data, now=soon)  # 다섯 곳이 여덟 곳으로
        self.assertEqual(len(data["alerts"]), 1)

    def test_bad_answers_fall_back_to_the_article(self):
        with self.reply(article=99, title_ko="Iran strikes"):
            (a,) = decide(items(IRAN))["alerts"]
        self.assertIsNone(a["title_ko"])                 # 한글이 없으면 번역으로 치지 않는다
        self.assertIn(a["title"], [t for _, t in IRAN])   # 없는 기사 번호면 대표 기사
        with self.reply(event="Z"):                       # 모르는 사건 표시
            self.assertEqual(decide(items(IRAN))["alerts"], [])

    def test_ai_outage_uses_strict_rules_and_asks_again(self):
        with patch.object(B.ai, "structured", side_effect=TimeoutError) as ask:
            self.assertEqual(len(decide(items(IRAN))["alerts"]), 1)          # 일곱 곳: 규칙만으로도 큰일
            data = decide(items(IRAN[:5]))
            self.assertEqual((data["alerts"], data["judged"]), ([], {}))     # 다섯 곳: 미루고 다음에 다시 묻는다
            decide(data=data, now=NOW + timedelta(minutes=10))
        self.assertEqual(ask.call_count, 3)

    def test_prompt_asks_for_one_alert_when_an_event_is_split(self):
        with self.reply():
            decide(items(IRAN))
        self.assertIn("가장 알맞은 하나만 보낸다", self.prompts[0])


class ServeTest(unittest.TestCase):
    def test_view_hides_inner_fields_and_expired_alerts(self):
        with patch.object(B.ai, "enabled", return_value=False):
            data = decide(items(IRAN))
        with patch.object(B, "_data", {**data, "checked": NOW.isoformat()}):
            got = B.view(NOW + timedelta(hours=1))
            self.assertEqual(B.view(NOW + timedelta(days=2))["items"], [])
        (x,) = got["items"]
        self.assertEqual(set(x), {*B.FIELDS, "until"})
        self.assertEqual(x["until"], (NOW + timedelta(days=2)).isoformat(timespec="seconds"))
        self.assertTrue(x["url"].startswith("https://"))

    def test_refresh_keeps_going_when_feeds_fail(self):
        good = items(IRAN)

        def fetch(feed):
            if feed[0] != "BBC":
                raise ConnectionError
            return good
        with patch.object(B, "_data", {}), patch.object(B.W, "_fetch_direct", side_effect=fetch), patch.object(B.W, "latest", return_value=[]), patch.object(B.ai, "enabled", return_value=False):
            data = B.refresh(NOW)
        self.assertEqual((len(data["pool"]), len(data["alerts"]), data["checked"]), (7, 1, NOW.isoformat(timespec="seconds")))
        with patch.object(B, "_data", data), patch.object(B.W, "_fetch_direct", side_effect=ConnectionError), patch.object(B.W, "latest", return_value=[]), patch.object(B.ai, "enabled", return_value=False):
            again = B.refresh(NOW + timedelta(minutes=10))
        self.assertEqual((again["alerts"], again["checked"]), (data["alerts"], data["checked"]))  # 모두 막히면 확인한 시각은 그대로

    def test_world_articles_are_shared_not_fetched_twice(self):
        rows = [{"source": "Reuters", "title": "t", "summary": None, "link": "https://r/1", "published": NOW}]
        with patch.object(B.W, "_latest", []), patch.object(B.W, "fetch_all", return_value=(rows, [])):
            B.W.world_top(NOW, use_ai=False)
            self.assertEqual(B.W.latest(), rows)


if __name__ == "__main__":
    unittest.main()
