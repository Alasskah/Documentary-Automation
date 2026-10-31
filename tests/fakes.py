"""Fake providers for tests: no network, no keys, no cost."""
from docuauto.assets import Asset, AssetKind
from docuauto.providers.base import (AudioResult, CostClass, ImageProvider, Kind, LLMProvider,
                                     LLMResult, ProviderInfo, VoiceProvider)


class FakeLLM(LLMProvider):
    info = ProviderInfo("fake-llm", Kind.LLM, CostClass.FREE_TIER, daily_quota=3)

    def generate(self, prompt, *, system="", json_mode=False, max_output_tokens=8192, temperature=0.7):
        return LLMResult(text=f"echo: {prompt}")


class FakeVoice(VoiceProvider):
    info = ProviderInfo("fake-voice", Kind.VOICE, CostClass.LOCAL_FREE)

    def synthesize(self, text, out_path, *, voice=""):
        return AudioResult(path=str(out_path), seconds=len(text) / 15)


class PaidImage(ImageProvider):
    info = ProviderInfo("pricey-image", Kind.IMAGE, CostClass.PAID)
    called = False

    def generate(self, prompt, out_path, *, size=(1920, 1080)):
        PaidImage.called = True
        return Asset(AssetKind.AI_IMAGE, str(out_path), "pricey-image", "x")
