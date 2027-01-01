import array
import math
import threading
import unittest
from unittest.mock import MagicMock, patch

import httpx
from groq import APIConnectionError, AuthenticationError, RateLimitError

from assistant import chat, conversation
from assistant.audio import levels, talk, voice
from assistant.errors import ToolError


def groq_error(kind, status):
    request = httpx.Request("POST", "https://example.com")
    return kind("bad", response=httpx.Response(status, request=request), body=None)


class ChatTest(unittest.TestCase):
    def setUp(self):
        self.chat = chat.Chat(MagicMock())
        self.chat.brief = MagicMock(note=None)
        self.chat.brief.respond.return_value = None
        self.pieces = []

    def send(self, message, **stream):
        with patch.object(chat, "stream_reply", **stream):
            return self.chat.send(message, self.pieces.append)

    def test_remembers_an_answered_message(self):
        self.assertEqual(self.send("Hi", return_value="Hello."), ("Hello.", None))
        self.assertEqual([m["content"] for m in self.chat.history], ["Hi", "Hello."])

    def test_forgets_a_message_that_failed(self):
        self.chat.brief.offer_plainly.return_value = ""
        error = APIConnectionError(request=httpx.Request("POST", "https://example.com"))
        reply, problem = self.send("Hi", side_effect=error)
        self.assertEqual(reply, "")
        self.assertIn("Could not reach Groq", problem)
        self.assertEqual(self.chat.history, [])

    def test_a_limit_is_explained_without_account_details(self):
        self.chat.brief.offer_plainly.return_value = ""
        for kind, wait, expected in (
            ("day", "14m24.5s", "daily limit has been reached. Try again in 14m."),
            ("minute", "7.2s", "per-minute limit has been reached. Try again in a minute."),
        ):
            error = groq_error(RateLimitError, 429)
            error.message = f"Limit in org_123, tokens per {kind}. Please try again in {wait}. Hm"
            _, problem = self.send("Hi", side_effect=error)
            self.assertEqual(problem, f"Groq's free {expected}")

    def test_cancelling_forgets_the_message(self):
        with self.assertRaises(KeyboardInterrupt):
            self.send("Hi", side_effect=KeyboardInterrupt)
        self.assertEqual(self.chat.history, [])

    def test_a_rejected_key_is_raised(self):
        with self.assertRaises(AuthenticationError):
            self.send("Hi", side_effect=groq_error(AuthenticationError, 401))

    def test_the_brief_is_passed_on_and_remembered(self):
        self.chat.brief.command.return_value = "Your brief."
        self.assertEqual(self.send("/morning"), ("Your brief.", None))
        self.assertEqual(self.pieces, ["Your brief."])
        self.assertEqual(self.chat.history[0]["content"], "Give me my brief.")


class PlansTest(unittest.TestCase):
    def test_checks_the_calendar_before_answering(self):
        call = {"id": "1", "name": "get_events", "arguments": '{"day": "tomorrow"}'}
        requests, shown = [], []

        def model(client, name, messages, allow_tools, on_text):
            requests.append(list(messages))
            if len(requests) == 1:
                return "", [call]
            on_text("You are free.")
            return "You are free.", []

        question = [{"role": "user", "content": "Am I free tomorrow?"}]
        with (
            patch.object(chat, "stream_message", model),
            patch.object(chat, "run_tool", return_value="the events") as run_tool,
        ):
            reply = chat.stream_reply(None, "model", question, shown.append)
        run_tool.assert_called_once_with("get_events", '{"day": "tomorrow"}')
        self.assertEqual(requests[1][-1]["content"], "the events")
        self.assertEqual((reply, shown), ("You are free.", ["You are free."]))

    def test_the_prompt_puts_checking_before_joking(self):
        prompt = chat.SYSTEM_PROMPT
        steps = ("decide for yourself which tools", "consider every tool",
                 "whether you need more", "give the facts", "only after them your wry remark")
        places = [prompt.index(step) for step in steps]
        self.assertEqual(places, sorted(places))


class SeveralToolsTest(unittest.TestCase):
    def test_can_use_several_tools_and_then_decide_to_use_more(self):
        def call(name):
            return {"id": name, "name": name, "arguments": "{}"}

        rounds = iter([
            ("", [call("get_events"), call("get_job_search_summary")]),
            ("", [call("get_weather")]),
            ("All clear.", []),
        ])
        with (
            patch.object(chat, "stream_message", side_effect=lambda *_, **__: next(rounds)),
            patch.object(chat, "run_tool", return_value="{}") as run_tool,
        ):
            reply = chat.stream_reply(None, "model", [], lambda text: None)
        self.assertEqual(
            [used.args[0] for used in run_tool.call_args_list],
            ["get_events", "get_job_search_summary", "get_weather"],
        )
        self.assertEqual(reply, "All clear.")


class ConversationTest(unittest.TestCase):
    def setUp(self):
        self.events = []
        patcher = patch.object(conversation, "Voice")
        self.voice = patcher.start().return_value
        self.addCleanup(patcher.stop)
        patcher = patch.object(conversation, "SoundMeter")
        self.meter = patcher.start().return_value
        self.addCleanup(patcher.stop)
        self.close = MagicMock()
        self.talk = conversation.Conversation(self.events.append, self.close)
        self.chat = self.talk._chat = MagicMock()
        self.chat.send.side_effect = lambda message, on_text, spoken: (
            on_text("Hello."), ("Hello.", None)
        )[1]

    def of_type(self, kind):
        return [e for e in self.events if e["type"] == kind]

    def test_answers_a_typed_message_aloud(self):
        self.assertTrue(self.talk.send(" Hi "))
        self.assertEqual(self.of_type("user"), [{"type": "user", "text": "Hi"}])
        self.assertEqual(self.of_type("text"), [{"type": "text", "text": "Hello."}])
        self.voice.start.return_value.add.assert_called_once_with("Hello.")
        self.voice.start.return_value.end.assert_called_once_with()
        self.assertTrue(self.of_type("state")[-1]["ready"])

    def test_takes_one_turn_at_a_time(self):
        accepted = []
        self.chat.send.side_effect = lambda *_: (
            accepted.append(self.talk.send("Again")), ("", None)
        )[1]
        self.talk.send("Hi")
        self.assertEqual(accepted, [False])

    def test_interrupting_stops_a_reply_being_written(self):
        def send(message, on_text, spoken):
            on_text("One. ")
            self.talk.interrupt()
            on_text("Two.")

        self.chat.send.side_effect = send
        self.talk.send("Hi")
        self.voice.stop.assert_called()
        self.assertEqual([e["text"] for e in self.of_type("text")], ["One. "])
        self.assertEqual(self.of_type("problem"), [])
        self.assertTrue(self.of_type("state")[-1]["ready"])

    def test_stays_usable_after_a_failure(self):
        for error in (RuntimeError("boom"), groq_error(AuthenticationError, 401)):
            self.chat.send.side_effect = error
            with patch.object(conversation.traceback, "print_exc"):
                self.assertTrue(self.talk.send("Hi"))
        self.assertEqual(len(self.of_type("problem")), 2)
        self.assertTrue(self.of_type("state")[-1]["ready"])

    def test_a_release_that_arrives_first_ends_the_recording(self):
        def capture(client, held, on_status):
            return "", f"held: {held()}"

        with patch.object(conversation, "capture", capture):
            self.talk.release(1)
            self.talk.talk(1)
            self.talk.talk(2)
        self.assertEqual(
            [e["text"] for e in self.of_type("problem")], ["held: False", "held: True"]
        )

    def test_speech_is_stopped_before_listening(self):
        def capture(client, held, on_status):
            self.voice.stop.assert_called()
            on_status("listening")
            return "Hi", None

        with patch.object(conversation, "capture", capture):
            self.talk.talk(1)
        self.assertIn("listening", [e["state"] for e in self.of_type("state")])
        message, _, spoken = self.chat.send.call_args[0]
        self.assertEqual((message, spoken), ("Hi", True))

    def test_the_ring_follows_whoever_is_talking(self):
        def followed():
            return self.meter.follow.call_args[0][0]

        self.talk._set_activity("listening")
        self.assertEqual(followed(), levels.MICROPHONE)
        self.talk._set_activity("thinking")
        self.assertIsNone(followed())
        self.talk._voice_changed("speaking")
        self.assertEqual(followed(), levels.SPEAKERS)
        self.talk._voice_changed("silent")
        self.assertIsNone(followed())

    def test_exit_closes_the_window(self):
        self.talk.send("/exit")
        self.close.assert_called_once_with()

    def test_works_offline_without_a_key(self):
        self.talk._chat = None
        with patch.object(
            conversation.Chat, "from_settings", side_effect=ToolError("No key.")
        ):
            self.talk.start()
        self.assertEqual(self.of_type("problem")[0]["text"], "No key.")
        self.assertEqual(self.of_type("state")[-1]["state"], "offline")
        self.assertFalse(self.talk.send("Hi"))


class StatusLinesTest(unittest.TestCase):
    def test_reuses_earlier_wordings_without_asking(self):
        lines = {name: ["One", "Two", "Three"] for name in conversation.STATUS_LINES}
        ask = MagicMock()
        with patch.object(conversation, "load_log", return_value={"lines": lines}):
            said = conversation.word_status_lines(ask)
        ask.assert_not_called()
        self.assertEqual(said.keys(), conversation.STATUS_LINES.keys())


class VoiceTest(unittest.TestCase):
    """Uses fake audio: fetching returns the text, and playing records it."""

    def setUp(self):
        self.played, self.offline, self.changes, self.notices = [], [], [], []
        self.fetch_problem = None
        self.playing, self.finish = threading.Event(), threading.Event()
        self.finish.set()

        async def fetch(text, wanted):
            if self.fetch_problem:
                raise self.fetch_problem
            return text.encode(), 1.5

        def play(audio, end, cancelled, on_start):
            on_start()
            self.played.append(audio.decode())
            self.playing.set()
            while not self.finish.wait(0.01) and not cancelled.is_set():
                pass

        def speak_offline(text, cancelled, on_start):
            on_start()
            self.offline.append(text)

        for name, fake in (
            ("fetch_audio", fetch), ("play_mp3", play), ("speak_offline", speak_offline),
        ):
            patcher = patch.object(voice, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.voice = voice.Voice(self.changes.append, self.notices.append)

    def test_speaks_each_sentence_in_order(self):
        self.voice.say("The first sentence. Then the second one! And a third")
        self.voice.wait()
        self.assertEqual(
            self.played, ["The first sentence.", "Then the second one!", "And a third"]
        )
        self.assertEqual(self.changes[0], "preparing")
        self.assertEqual(self.changes[-1], "silent")

    def test_speaks_before_the_reply_is_finished(self):
        speech = self.voice.start()
        for piece in ("I'll take ", "care of it.", " "):
            speech.add(piece)
        self.assertTrue(self.playing.wait(5))
        self.assertEqual(self.played, ["I'll take care of it."])
        speech.end()
        self.voice.wait()

    def test_stop_silences_everything_still_to_come(self):
        self.finish.clear()
        speech = self.voice.start()
        speech.add("The first sentence. Then the second one. ")
        self.assertTrue(self.playing.wait(5))
        self.voice.stop()
        speech.add("Something written afterwards. ")
        speech.end()
        self.voice.wait()
        self.assertEqual(self.played, ["The first sentence."])
        self.assertEqual(self.changes[-1], "silent")

    def test_the_rest_of_a_reply_goes_offline_after_a_failure(self):
        self.fetch_problem = OSError("no network")
        self.voice.say("The first sentence. Then the second one.")
        self.voice.wait()
        self.assertEqual(self.played, [])
        self.assertEqual(self.offline, ["The first sentence.", "Then the second one."])
        self.assertEqual(len(self.notices), 1)

    def test_nothing_to_say(self):
        self.voice.say(" ... ")
        self.voice.wait()
        self.assertEqual((self.played, self.offline), ([], []))

    def test_splits_only_at_the_ends_of_sentences(self):
        for text in (
            "It is 5:09 a.m. on a Monday", "Ask Dr. Watson about it", "Fit 7.5 is good",
            "Of course. It is raining", "Meet J. Smith at noon",
        ):
            self.assertEqual(voice.split_sentences(text), ([], text))
        self.assertEqual(
            voice.split_sentences("He said \u201cgood grief.\u201d Then he left. Now"),
            (["He said \u201cgood grief.\u201d", "Then he left."], "Now"),
        )


class SoundTest(unittest.TestCase):
    def tone(self, frequency, volume=6000):
        return array.array("h", [
            int(volume * math.sin(2 * math.pi * frequency * i / levels.SAMPLE_RATE))
            for i in range(levels.WINDOW)
        ])

    def test_each_pitch_moves_its_own_band(self):
        for frequency, band in ((150, "low"), (900, "mid"), (4000, "high")):
            measured = levels.Scale().levels(self.tone(frequency))
            self.assertEqual(max(measured, key=measured.get), band)
            self.assertEqual(sorted(measured.values())[:1], [0])
            self.assertEqual(measured[band], 1)

    def test_louder_is_higher(self):
        scale = levels.Scale()
        loud, soft = (scale.levels(self.tone(150, v))["low"] for v in (6000, 1500))
        self.assertGreater(loud, soft)
        self.assertGreater(soft, 0)

    def test_silence_and_too_little_sound_are_still(self):
        for samples in (array.array("h", [0] * 256), array.array("h", [900] * 9)):
            self.assertEqual(set(levels.Scale().levels(samples).values()), {0})

    def test_adapts_to_a_quiet_microphone(self):
        scale = levels.Scale()
        first = scale.levels(self.tone(150, 200))["low"]
        for _ in range(400):
            last = scale.levels(self.tone(150, 200))["low"]
        self.assertGreater(last, first)
        self.assertEqual(scale.levels(self.tone(150, 1))["low"], 0)


class MicrophoneTest(unittest.TestCase):
    def test_reopens_a_microphone_that_was_unplugged(self):
        records = []

        def mci(command):
            if command.startswith("record"):
                records.append(command)
                if len(records) == 1:
                    raise OSError("gone")

        microphone, started = talk.Microphone(), []
        with (
            patch.object(talk, "mci", mci),
            patch.object(microphone, "_record", return_value=b"audio"),
        ):
            audio = microphone.record_while(lambda: False, lambda: started.append(1))
        self.assertEqual((audio, started, len(records)), (b"audio", [1], 2))


class RetryTest(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(chat.resting, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def limited(self, wait, message="requests per minute"):
        request = httpx.Request("POST", "https://example.com")
        response = httpx.Response(429, request=request, headers={"retry-after": wait})
        return RateLimitError(message, response=response, body=None)

    def test_waits_out_only_a_short_limit(self):
        client = MagicMock()
        send = client.with_options.return_value.chat.completions.create
        with patch.object(chat.time, "sleep") as sleep:
            send.side_effect = [self.limited("3"), "reply"]
            self.assertEqual(chat.create(client, 30, "a"), "reply")
            sleep.assert_called_once_with(3)
            send.side_effect = [self.limited("55")]
            with self.assertRaises(RateLimitError):
                chat.create(client, 30, "a")
            sleep.assert_called_once()

    def test_a_backup_stands_in_until_the_daily_limit_passes(self):
        client, used, now = MagicMock(), [], [1000]
        spent = {"openai/gpt-oss-20b"}

        def send(model):
            used.append(model)
            if model in spent:
                raise self.limited("864", "requests per day")
            return "reply"

        client.with_options.return_value.chat.completions.create = send
        with patch.object(chat.time, "monotonic", lambda: now[0]):
            for _ in range(2):  # the second goes straight to the backup
                chat.create(client, 30, "openai/gpt-oss-20b")
            self.assertEqual(
                used, ["openai/gpt-oss-20b", chat.DEFAULT_MODEL, chat.DEFAULT_MODEL]
            )
            spent.clear()
            now[0] += 900
            chat.create(client, 30, "openai/gpt-oss-20b")
            self.assertEqual(used[-1], "openai/gpt-oss-20b")

    def test_gives_up_once_every_model_is_out(self):
        client = MagicMock()
        send = client.with_options.return_value.chat.completions.create
        send.side_effect = lambda model: (_ for _ in ()).throw(
            self.limited("864", "requests per day")
        )
        with self.assertRaises(RateLimitError):
            chat.create(client, 30, chat.DEFAULT_MODEL)
        self.assertEqual(send.call_count, 2)


if __name__ == "__main__":
    unittest.main()
