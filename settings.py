"""교육의 환경 변수 설정을 Windows 로컬 실행에 맞춰 보완. 키 값 출력 없음."""
from dataclasses import dataclass, field
import os
from pathlib import Path

from dotenv import dotenv_values

DEFAULT_MODEL = "gpt-6-luna"
DEFAULT_FALLBACK_MODEL = "gpt-5-nano"


def read_windows_environment(name: str) -> tuple[str, str]:
    """실행 후 등록된 영구 환경 변수도 읽는다. 지정한 이름만 조회하며 변경하지 않는다."""
    if os.name != "nt":
        return "", ""
    import winreg
    for root, path, source in [
        (winreg.HKEY_CURRENT_USER, "Environment", "사용자 환경 변수"),
        (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment", "시스템 환경 변수"),
    ]:
        try:
            with winreg.OpenKey(root, path) as key:
                value, _ = winreg.QueryValueEx(key, name)
            if str(value).strip():
                return str(value).strip(), source
        except OSError:
            continue
    return "", ""


def environment_value(name: str) -> tuple[str, str]:
    # 명시적인 빈 프로세스 값은 로컬 설정/테스트에서 영구 환경 변수 상속을 끌 수 있다.
    if name in os.environ:
        return os.environ[name].strip(), "실행 환경 변수"
    return read_windows_environment(name)


@dataclass(frozen=True)
class Settings:
    api_key: str = field(repr=False)
    model: str = DEFAULT_MODEL
    fallback_model: str = DEFAULT_FALLBACK_MODEL
    key_source: str = "미설정"


def get_settings() -> Settings:
    config = dotenv_values(Path(__file__).resolve().parent / ".env")
    key, source = environment_value("OPENAI_API_KEY")
    if not key and "OPENAI_API_KEY" not in os.environ:
        import streamlit as st
        try:
            key = str(st.secrets.get("OPENAI_API_KEY", "")).strip()
        except (FileNotFoundError, st.errors.StreamlitSecretNotFoundError):
            key = ""
        source = "Streamlit secrets" if key else source
        if not key:
            key = (config.get("OPENAI_API_KEY") or "").strip()
            source = ".env" if key else "미설정"
    model, _ = environment_value("OPENAI_MODEL")
    fallback, _ = environment_value("OPENAI_FALLBACK_MODEL")
    model = model or (config.get("OPENAI_MODEL") or "").strip() or DEFAULT_MODEL
    fallback = fallback or (config.get("OPENAI_FALLBACK_MODEL") or "").strip() or DEFAULT_FALLBACK_MODEL
    return Settings(key, model, fallback, source if key else "미설정")
