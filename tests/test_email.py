from radar.email_relatorio import ConfigEmail, deve_enviar, montar_mensagem
from radar.pipeline import ResultadoExecucao


def test_deve_enviar_so_com_documento_novo():
    assert deve_enviar(ResultadoExecucao(resumidos=1))
    assert not deve_enviar(ResultadoExecucao(ja_processados=3))
    assert not deve_enviar(ResultadoExecucao(descartados=2))
    assert not deve_enviar(ResultadoExecucao(erros=1))


def test_mensagem_tem_texto_e_html():
    config = ConfigEmail(remetente="a@x.com", senha="s", destinatarios=["b@x.com", "c@x.com"])
    md = "# Radar\n\n| Ticker | Valor |\n|---|---|\n| ITUB4 | 0,20 |\n\n[documento](https://cvm.gov.br)"
    msg = montar_mensagem(md, "Assunto", config)
    assert msg["To"] == "b@x.com, c@x.com"
    texto = msg.get_body(("plain",)).get_content()
    html = msg.get_body(("html",)).get_content()
    assert "# Radar" in texto
    assert "<table>" in html and '<a href="https://cvm.gov.br">' in html


def test_config_do_ambiente(monkeypatch):
    monkeypatch.setenv("RADAR_EMAIL_DE", "eu@x.com")
    monkeypatch.setenv("RADAR_EMAIL_SENHA", "s")
    monkeypatch.delenv("RADAR_EMAIL_PARA", raising=False)
    assert ConfigEmail.do_ambiente().destinatarios == ["eu@x.com"]
