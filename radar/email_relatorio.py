"""Envio do relatório por e-mail (SMTP; por padrão, Gmail com senha de app).

Configuração no .env (ou nos secrets do GitHub Actions):
    RADAR_EMAIL_DE      conta que envia (ex.: voce@gmail.com)
    RADAR_EMAIL_SENHA   senha de app do Gmail (não é a senha normal da conta)
    RADAR_EMAIL_PARA    destinatário(s), separados por vírgula (padrão: o próprio remetente)
    RADAR_SMTP_HOST     padrão smtp.gmail.com
    RADAR_SMTP_PORTA    padrão 465 (SSL)
"""

from __future__ import annotations

import smtplib
from dataclasses import dataclass
from email.message import EmailMessage

from radar.config import env
from radar.pipeline import ResultadoExecucao

ESTILO = """
body { font-family: -apple-system, Segoe UI, Roboto, Arial, sans-serif; color: #1f2328;
       max-width: 760px; margin: 0 auto; padding: 16px; line-height: 1.5; }
h1 { font-size: 22px; } h2 { font-size: 18px; border-bottom: 1px solid #d0d7de; padding-bottom: 4px; }
h3 { font-size: 16px; margin-bottom: 2px; }
table { border-collapse: collapse; } th, td { border: 1px solid #d0d7de; padding: 4px 8px; }
a { color: #0969da; }
"""


class ErroEmail(Exception):
    """Configuração ausente ou falha ao falar com o servidor SMTP."""


@dataclass
class ConfigEmail:
    remetente: str
    senha: str
    destinatarios: list[str]
    host: str = "smtp.gmail.com"
    porta: int = 465

    @classmethod
    def do_ambiente(cls) -> "ConfigEmail":
        remetente, senha = env("RADAR_EMAIL_DE"), env("RADAR_EMAIL_SENHA")
        if not remetente or not senha:
            raise ErroEmail("Defina RADAR_EMAIL_DE e RADAR_EMAIL_SENHA para enviar o relatório por e-mail.")
        para = env("RADAR_EMAIL_PARA", remetente)
        return cls(
            remetente=remetente,
            senha=senha,
            destinatarios=[e.strip() for e in para.split(",") if e.strip()],
            host=env("RADAR_SMTP_HOST", "smtp.gmail.com"),
            porta=int(env("RADAR_SMTP_PORTA", "465")),
        )


def deve_enviar(resultado: ResultadoExecucao) -> bool:
    """Só manda quando esta execução resumiu algo novo.

    O relatório cobre vários dias, então mandar sempre repetiria documentos já vistos.
    Erros já são avisados pelo GitHub Actions (execução vermelha).
    """
    return resultado.resumidos > 0


def markdown_para_html(conteudo: str) -> str:
    import markdown

    corpo = markdown.markdown(conteudo, extensions=["tables"])
    return f"<!doctype html><html><head><meta charset='utf-8'><style>{ESTILO}</style></head><body>{corpo}</body></html>"


def montar_mensagem(conteudo: str, assunto: str, config: ConfigEmail) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = assunto
    msg["From"] = config.remetente
    msg["To"] = ", ".join(config.destinatarios)
    msg.set_content(conteudo)  # texto puro (o próprio Markdown), para clientes sem HTML
    msg.add_alternative(markdown_para_html(conteudo), subtype="html")
    return msg


def enviar_relatorio(conteudo: str, assunto: str, config: ConfigEmail | None = None) -> list[str]:
    """Envia o relatório e devolve a lista de destinatários."""
    config = config or ConfigEmail.do_ambiente()
    msg = montar_mensagem(conteudo, assunto, config)
    try:
        with smtplib.SMTP_SSL(config.host, config.porta, timeout=60) as smtp:
            smtp.login(config.remetente, config.senha)
            smtp.send_message(msg)
    except (smtplib.SMTPException, OSError) as exc:
        raise ErroEmail(f"Falha ao enviar e-mail por {config.host}:{config.porta}: {exc}") from exc
    return config.destinatarios
