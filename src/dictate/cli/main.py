"""``dictate`` command-line interface: run, doctor, status, last, config, service."""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import logging
import os
import shutil
import signal
import subprocess
import sys
from collections.abc import Sequence

from dictate.core.config import AppConfig
from dictate.core.errors import ConfigError, DictationError
from dictate.core.interfaces import (
    AudioSource,
    ContextProvider,
    HotkeyListener,
    STTProvider,
    TextInjector,
)
from dictate.core.orchestrator import Orchestrator
from dictate.core.state_machine import DictationState
from dictate.pipeline.cleanup import CleanupPipeline
from dictate.pipeline.snippets import DEFAULT_SNIPPETS, SnippetManager
from dictate.pipeline.validator import OutputValidator
from dictate.pipeline.vocabulary import DEFAULT_VOCABULARY, VocabularyManager
from dictate.platform_adapters import factory
from dictate.providers.fakes import (
    FakeAudio,
    FakeContext,
    FakeHotkey,
    FakeInjector,
    FakeNotifier,
    FakeSTT,
)

logger = logging.getLogger("dictate")


def build_cleanup(config: AppConfig) -> CleanupPipeline:
    """Starter vocabulary, overridden or extended by the user's dictionary.toml."""
    vocabulary = VocabularyManager(DEFAULT_VOCABULARY)
    snippets = SnippetManager(DEFAULT_SNIPPETS)
    user_vocabulary = VocabularyManager.from_toml(config.dictionary_path)
    for spoken, written in user_vocabulary.corrections.items():
        vocabulary.add(spoken, written)
    for trigger, expansion in SnippetManager.from_toml(config.dictionary_path).snippets.items():
        snippets.add(trigger, expansion)
    return CleanupPipeline(
        config.cleanup,
        vocabulary,
        snippets,
        OutputValidator(),
        rewrite=None,  # M5 adds the Ollama provider; until then rules-only (D4)
        rewrite_timeout_s=config.llm.timeout_s,
    )


def build_stt(config: AppConfig) -> STTProvider:
    from dictate.providers.stt_faster_whisper import FasterWhisperSTT

    return FasterWhisperSTT(config.stt)


async def _announce(state: DictationState) -> None:
    print(f"[status] {state.value}", flush=True)


async def run_daemon(config: AppConfig, simulate: bool) -> int:
    notifier = FakeNotifier() if simulate else factory.create_notifier(config)
    if simulate:
        hotkey: HotkeyListener = FakeHotkey()
        audio: AudioSource = FakeAudio()
        context: ContextProvider = FakeContext()
        injector: TextInjector = FakeInjector()
        stt: STTProvider = FakeSTT(
            "um hello comma this is a simulated test new line four thirty period"
        )
    else:
        hotkey = factory.create_hotkey_listener(config)
        audio = factory.create_audio_source(config)
        context = factory.create_context_provider(config)
        injector = factory.create_text_injector(config)
        stt = build_stt(config)

    orchestrator = Orchestrator(
        config, stt, build_cleanup(config), injector, hotkey, context, audio, notifier
    )
    orchestrator.on_status_change = _announce

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):  # SIGTERM is what `systemctl stop` sends
        loop.add_signal_handler(sig, stop.set)

    try:
        await orchestrator.start()
        if simulate:
            assert isinstance(hotkey, FakeHotkey) and isinstance(injector, FakeInjector)
            hotkey.press()
            await asyncio.sleep(0.4)
            hotkey.release()
            await orchestrator.wait_idle(timeout=10)
            last = injector.get_last_text()
            print(f"[simulate] injected: {last!r}")
            print(f"[simulate] timings (ms): {orchestrator.last_timings}")
            return 0 if last else 1
        print(f"Dictation running. Hold {config.hotkey.key} to speak. Ctrl+C to quit.", flush=True)
        await stop.wait()
        print("Shutting down...", flush=True)
        return 0
    finally:
        await orchestrator.stop()


def _have_module(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def doctor(config: AppConfig) -> int:
    """Report what works on this machine and how to fix what does not."""
    platform = factory.detect_platform()
    problems = 0
    print("=== dictate doctor ===")
    print(f"Platform: {platform.os_name}, session type: {platform.session_type}")
    print(f"Config: {config.config_dir}\nData:   {config.data_dir}\nCache:  {config.cache_dir}\n")

    checks: list[tuple[str, bool, str]] = [
        (
            "xdotool (paste/typing, window id)",
            shutil.which("xdotool") is not None,
            "sudo apt install xdotool",
        ),
        ("xclip (clipboard)", shutil.which("xclip") is not None, "sudo apt install xclip"),
        ("xprop (window info)", shutil.which("xprop") is not None, "sudo apt install x11-utils"),
        (
            "notify-send (notifications)",
            shutil.which("notify-send") is not None,
            "sudo apt install libnotify-bin",
        ),
        ("python: evdev (hotkey)", _have_module("evdev"), "pip install 'dictate[x11]'"),
        (
            "python: sounddevice (microphone)",
            _have_module("sounddevice"),
            "pip install 'dictate[audio]'",
        ),
        (
            "python: webrtcvad (silence detection)",
            _have_module("webrtcvad"),
            "pip install 'dictate[audio]'",
        ),
        (
            "python: faster_whisper (speech to text)",
            _have_module("faster_whisper"),
            "pip install 'dictate[stt]'",
        ),
    ]
    for label, ok, fix in checks:
        print(f"  {'OK ' if ok else 'FAIL'} {label}" + ("" if ok else f"\n       fix: {fix}"))
        problems += 0 if ok else 1

    print("\nAdapter capabilities:")
    for name, caps in factory.get_adapter_capabilities(config).items():
        print(f"  {name}: {caps.name}  [{', '.join(sorted(caps.flags)) or 'none'}]")

    print("\nConfiguration:")
    print(f"  hotkey={config.hotkey.key}  model={config.stt.model}")
    print(f"  llm_enabled={config.cleanup.enable_llm}")
    print(f"\n{'Everything looks good.' if not problems else f'{problems} problem(s) found.'}")
    return 1 if problems else 0


def config_command(config: AppConfig, show: bool, edit: bool) -> int:
    if show:
        print(config.to_toml().strip())
        return 0
    if edit:
        path = config.config_dir / "config.toml"
        if not path.exists():
            config.save(path)
        # WHY an argument list: $EDITOR may contain spaces/options but is never run via a shell.
        editor = (os.environ.get("EDITOR") or "nano").split()
        subprocess.run([*editor, str(path)], check=False)  # noqa: S603
        return 0
    print("Use --show or --edit")
    return 2


def service_command(config: AppConfig, action: str) -> int:
    installer = factory.create_service_installer(config)
    if action == "install":
        ok = installer.install()
        print(
            "Service installed and enabled. Start it with: systemctl --user start dictate.service"
            if ok
            else "Could not install the service (is systemd available?)"
        )
    else:
        ok = installer.uninstall()
        print("Service removed." if ok else "Could not remove the service.")
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dictate", description="Local-first voice dictation")
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="debug logging (never logs your words)"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run the dictation daemon")
    run.add_argument(
        "--simulate",
        action="store_true",
        help="run one fake session end to end (no mic, no keyboard)",
    )
    sub.add_parser("doctor", help="check this machine and explain fixes")
    sub.add_parser("status", help="show daemon status (needs daemon IPC, milestone M7)")
    sub.add_parser("last", help="re-paste the last result (needs daemon IPC, milestone M7)")
    cfg = sub.add_parser("config", help="show or edit configuration")
    cfg.add_argument("--show", action="store_true")
    cfg.add_argument("--edit", action="store_true")
    svc = sub.add_parser("service", help="manage the systemd user service")
    svc.add_argument("action", choices=["install", "uninstall"])
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    # WHY: logs are structured key=value lines and never include transcripts or audio.
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    try:
        config = AppConfig.load()
        if args.command == "run":
            return asyncio.run(run_daemon(config, args.simulate))
        if args.command == "doctor":
            return doctor(config)
        if args.command == "config":
            return config_command(config, args.show, args.edit)
        if args.command == "service":
            return service_command(config, args.action)
        print(
            f"`dictate {args.command}` needs the daemon IPC socket, which arrives in milestone M7."
        )
        return 2
    except ConfigError as exc:
        print(f"Configuration problem: {exc}", file=sys.stderr)
        return 2
    except DictationError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


__all__ = ["main"]
