"""Integração com a API de manutenção do MeuSGS.

Envio (POST /chamados): numero_os, setor, servico, fotos e, se houver, mesa e solicitante.
A API não tem campo de data. A data do encaminhamento entra na primeira linha de `servico`
e fica gravada aqui para auditoria. O MeuSGS devolve `recebido_em`.

Retorno (consulta ou aviso): os_sgs.numero, atendimento.concluido_em,
atendimento.executado_por e fotos_servico. Os links das fotos deles valem 7 dias,
então a cópia é baixada na hora.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import requests
from sqlalchemy.dialects.mysql import MEDIUMTEXT

from models import (
    ChamadoAtendimento,
    ChamadoEncaminhamento,
    ChamadoFoto,
    ChamadoTecnico,
    STATUS_AGUARDANDO_INTEGRACAO,
    TIPO_FOTO_CONSERTO,
    TIPO_FOTO_ENCAMINHAMENTO,
    TIPO_HOP_DEVOLVER,
    _fold_setor,
    db,
    fmt_brasilia,
    normalizar_setor_chamado,
    now_brasilia,
    status_fechado,
    to_brasilia_naive,
)

URL_PADRAO = 'https://meusgs.saogeraldoservice.com/api/integracoes/manutencao'
_ARQUIVO_LOCAL = Path(__file__).resolve().parent / 'instance' / 'integracao_sgs.env'
_PASTA_FOTOS = Path(__file__).resolve().parent / 'static' / 'uploads' / 'integracao'
_RAIZ_STATIC = Path(__file__).resolve().parent / 'static'
_EXT_ENVIO = {'.jpg', '.jpeg', '.png', '.webp'}
_MAX_FOTO = 5 * 1024 * 1024
_MAX_FOTOS = 5
_MAX_SERVICO = 4000
_NUMERO_OS = re.compile(r'^[A-Za-z0-9._-]{1,64}$')
_SITUACOES_FIM = {'concluido', 'recusado', 'cancelado'}

SITUACOES = {
    'aguardando_aceite': 'Aguardando aceite',
    'recusado': 'Recusado',
    'em_atendimento': 'Em atendimento',
    'aguardando_validacao': 'Aguardando validação',
    'concluido': 'Concluído',
    'cancelado': 'Cancelado',
}


class IntegracaoErro(Exception):
    pass


class IntegracaoManutencao(db.Model):
    """Um envio por chamado e o último retorno conhecido."""

    __tablename__ = 'integracao_manutencao'

    id = db.Column(db.Integer, primary_key=True)
    chamado_id = db.Column(db.Integer, db.ForeignKey('chamados.id'), nullable=False, unique=True, index=True)
    numero_os = db.Column(db.String(64), nullable=False, index=True)
    setor = db.Column(db.String(120), nullable=False)
    servico = db.Column(db.Text)
    data_atendimento = db.Column(db.DateTime)
    solicitante = db.Column(db.String(120))
    mesa = db.Column(db.String(120))
    fotos_envio_json = db.Column(db.Text)
    enviado_em = db.Column(db.DateTime, default=now_brasilia, index=True)
    envio_http = db.Column(db.Integer)
    envio_ok = db.Column(db.Boolean, default=False, nullable=False)
    envio_erro = db.Column(db.String(500))
    duplicado = db.Column(db.Boolean, default=False, nullable=False)
    situacao = db.Column(db.String(40), index=True)
    os_sgs = db.Column(db.String(64))
    executado_por = db.Column(db.String(500))
    concluido_em = db.Column(db.DateTime)
    o_que_foi_feito = db.Column(db.Text)
    como_foi_feito = db.Column(db.Text)
    recusa_motivo = db.Column(db.Text)
    recebido_em_sgs = db.Column(db.String(40))
    fotos_retorno_json = db.Column(db.Text)
    payload_envio_json = db.Column(MEDIUMTEXT().with_variant(db.Text(), 'sqlite'))
    payload_retorno_json = db.Column(MEDIUMTEXT().with_variant(db.Text(), 'sqlite'))
    atualizado_em = db.Column(db.DateTime)
    usuario_id = db.Column(db.Integer, db.ForeignKey('usuarios.id'))
    chamado = db.relationship('Chamado', foreign_keys=[chamado_id])
    usuario = db.relationship('Usuario', foreign_keys=[usuario_id])


class IntegracaoEvento(db.Model):
    """Cada ida e volta com o MeuSGS, para auditoria."""

    __tablename__ = 'integracao_eventos'

    id = db.Column(db.Integer, primary_key=True)
    integracao_id = db.Column(
        db.Integer, db.ForeignKey('integracao_manutencao.id'), nullable=False, index=True
    )
    direcao = db.Column(db.String(10), nullable=False)
    origem = db.Column(db.String(20), nullable=False)
    http_status = db.Column(db.Integer)
    evento = db.Column(db.String(40))
    situacao = db.Column(db.String(40))
    sucesso = db.Column(db.Boolean, default=False, nullable=False)
    erro = db.Column(db.String(500))
    corpo = db.Column(MEDIUMTEXT().with_variant(db.Text(), 'sqlite'))
    criado_em = db.Column(db.DateTime, default=now_brasilia, index=True)
    integracao = db.relationship('IntegracaoManutencao', backref=db.backref('eventos', lazy='dynamic'))


def _carregar_arquivo():
    if not _ARQUIVO_LOCAL.is_file():
        return
    texto = _ARQUIVO_LOCAL.read_text(encoding='utf-8-sig')
    for linha in texto.splitlines():
        linha = linha.strip()
        if not linha or linha.startswith('#') or '=' not in linha:
            continue
        chave, valor = linha.split('=', 1)
        chave = chave.strip()
        valor = valor.strip().strip('"').strip("'")
        if not chave or not valor:
            continue
        if not (os.environ.get(chave) or '').strip():
            os.environ[chave] = valor


def configuracao():
    _carregar_arquivo()
    base = (os.environ.get('SGS_MANUTENCAO_BASE_URL') or URL_PADRAO).strip().rstrip('/')
    return {
        'base': base,
        'chave': (os.environ.get('SGS_MANUTENCAO_CHAVE') or '').strip(),
        'segredo': (os.environ.get('SGS_MANUTENCAO_WEBHOOK_SEGREDO') or '').strip(),
        'publica': (os.environ.get('SGS_PUBLIC_BASE_URL') or '').strip().rstrip('/'),
    }


def setor_vai_integracao(valor):
    """Obra e Elétrica (ou Elétrico) seguem para o MeuSGS, sem técnico local."""
    nome = normalizar_setor_chamado(valor)
    chave = _fold_setor(nome or valor)
    if chave == 'obra':
        return nome or 'Obra'
    if chave in ('eletrica', 'eletrico'):
        return nome or 'Elétrica'
    return ''


def numero_os_api(numero):
    bruto = (numero or '').strip()
    if _NUMERO_OS.match(bruto):
        return bruto
    limpo = re.sub(r'[^A-Za-z0-9._-]', '-', bruto)[:64].strip('.-_')
    if not limpo or not _NUMERO_OS.match(limpo):
        raise IntegracaoErro('Número da OS inválido para a integração.')
    return limpo


def montar_servico(instrucoes, quando):
    """A data vai no texto porque o POST do MeuSGS não tem campo de data."""
    texto_data = fmt_brasilia(quando) or ''
    corpo = (instrucoes or '').strip()
    servico = 'Data: %s\n%s' % (texto_data, corpo) if texto_data else corpo
    return servico[:_MAX_SERVICO]


def assinatura_confere(corpo, cabecalho, segredo=None):
    segredo = configuracao()['segredo'] if segredo is None else segredo
    recebido = (cabecalho or '').strip()
    if not segredo or not recebido or corpo is None:
        return False
    if isinstance(corpo, str):
        corpo = corpo.encode('utf-8')
    esperada = 'sha256=' + hmac.new(segredo.encode('utf-8'), corpo, hashlib.sha256).hexdigest()
    if len(esperada) != len(recebido):
        return False
    return hmac.compare_digest(esperada, recebido)


def rotulo_situacao(valor, envio_ok=True):
    if not valor and not envio_ok:
        return 'Falha no envio'
    return SITUACOES.get(valor or '', valor or '—')


def _cortar(texto, limite=60000):
    if texto is None:
        return None
    texto = str(texto)
    if len(texto) <= limite:
        return texto
    return texto[:limite] + '…'


def _json_lista(texto):
    try:
        data = json.loads(texto or '[]')
    except (TypeError, ValueError):
        return []
    return data if isinstance(data, list) else []


def _parse_iso(valor):
    if not valor or not isinstance(valor, str):
        return None
    try:
        dt = datetime.fromisoformat(valor.strip().replace('Z', '+00:00'))
    except ValueError:
        return None
    return to_brasilia_naive(dt)


def _http_json(method, path, payload=None, timeout=25):
    cfg = configuracao()
    if not cfg['chave']:
        raise IntegracaoErro('Chave da integração não configurada.')
    url = cfg['base'] + path
    headers = {
        'Authorization': 'Bearer ' + cfg['chave'],
        'Accept': 'application/json',
    }
    try:
        if method == 'GET':
            resp = requests.get(url, headers=headers, timeout=timeout)
        else:
            resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
    except requests.RequestException as exc:
        raise IntegracaoErro('Sem resposta do MeuSGS: %s' % exc) from exc
    try:
        data = resp.json()
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    if resp.status_code in (200, 201):
        return resp.status_code, data
    if resp.status_code == 429:
        raise IntegracaoErro('MeuSGS limitou os envios. Tente de novo em 1 minuto.')
    erro = data.get('erro') or data.get('message') or (resp.text or '')[:240]
    raise IntegracaoErro('MeuSGS respondeu %s: %s' % (resp.status_code, erro or 'sem detalhe'))


def _fotos_para_envio(chamado, atendimento):
    consulta = ChamadoFoto.query.filter_by(
        chamado_id=chamado.id,
        tipo=TIPO_FOTO_ENCAMINHAMENTO,
    )
    if atendimento is not None and getattr(atendimento, 'id', None):
        da_gravacao = consulta.filter_by(atendimento_id=atendimento.id).order_by(ChamadoFoto.id.asc()).all()
        fotos = da_gravacao or consulta.order_by(ChamadoFoto.id.desc()).limit(_MAX_FOTOS).all()
    else:
        fotos = consulta.order_by(ChamadoFoto.id.desc()).limit(_MAX_FOTOS).all()
    enviadas = []
    meta = []
    for foto in fotos:
        if len(enviadas) >= _MAX_FOTOS:
            break
        nome = (foto.nome_original or Path(foto.caminho).name or 'foto.jpg')[:180]
        ext = Path(nome).suffix.lower() or Path(foto.caminho or '').suffix.lower()
        caminho = _RAIZ_STATIC / (foto.caminho or '')
        if ext not in _EXT_ENVIO:
            meta.append({'nome': nome, 'caminho': foto.caminho, 'enviada': False, 'erro': 'Formato não aceito pelo MeuSGS (use JPG, PNG ou WEBP).'})
            continue
        if not caminho.is_file():
            meta.append({'nome': nome, 'caminho': foto.caminho, 'enviada': False, 'erro': 'Arquivo não encontrado.'})
            continue
        tamanho = caminho.stat().st_size
        if tamanho > _MAX_FOTO:
            meta.append({'nome': nome, 'caminho': foto.caminho, 'enviada': False, 'erro': 'Foto acima de 5 MB.'})
            continue
        bruto = caminho.read_bytes()
        enviadas.append({
            'nome': nome,
            'base64': base64.b64encode(bruto).decode('ascii'),
        })
        meta.append({'nome': nome, 'caminho': foto.caminho, 'enviada': True})
    return enviadas, meta


def _payload_sem_foto(payload):
    copia = dict(payload)
    fotos = []
    for foto in copia.get('fotos') or []:
        if isinstance(foto, dict):
            fotos.append({'nome': foto.get('nome'), 'bytes': 'omitido'})
    if fotos:
        copia['fotos'] = fotos
    return copia


def _registrar_evento(row, direcao, origem, sucesso, http_status=None, evento=None, situacao=None, erro=None, corpo=None):
    db.session.add(IntegracaoEvento(
        integracao_id=row.id,
        direcao=direcao,
        origem=origem,
        http_status=http_status,
        evento=(evento or '')[:40] or None,
        situacao=(situacao or '')[:40] or None,
        sucesso=bool(sucesso),
        erro=_cortar(erro, 500) if erro else None,
        corpo=_cortar(corpo),
        criado_em=now_brasilia(),
    ))


def _host_permitido(url):
    alvo = urlparse(url or '')
    origem = urlparse(configuracao()['base'])
    return (
        alvo.scheme == 'https'
        and bool(alvo.hostname)
        and alvo.hostname == origem.hostname
    )


def baixar_fotos_servico(numero_os, fotos):
    """Copia as fotos do serviço. O link do MeuSGS expira em 7 dias."""
    salvas = []
    if not isinstance(fotos, list):
        return salvas
    _PASTA_FOTOS.mkdir(parents=True, exist_ok=True)
    seguro = re.sub(r'[^A-Za-z0-9._-]', '-', numero_os or 'os')[:40]
    for indice, foto in enumerate(fotos[:_MAX_FOTOS], start=1):
        if not isinstance(foto, dict):
            continue
        url = (foto.get('url') or '').strip()
        nome = (foto.get('nome') or ('foto-%s.jpg' % indice))[:180]
        item = {
            'nome': nome,
            'descricao': (foto.get('descricao') or '')[:300],
            'url': url[:500],
        }
        ext = Path(nome).suffix.lower()
        if ext not in _EXT_ENVIO:
            ext = '.jpg'
        destino_nome = '%s_%s%s' % (seguro, indice, ext)
        destino = _PASTA_FOTOS / destino_nome
        if not _host_permitido(url):
            item['erro'] = 'Endereço da foto fora do MeuSGS.'
            salvas.append(item)
            continue
        try:
            resp = requests.get(url, timeout=20, stream=True)
            resp.raise_for_status()
            conteudo = resp.content
            if len(conteudo) > _MAX_FOTO:
                item['erro'] = 'Foto acima de 5 MB.'
            elif not conteudo:
                item['erro'] = 'Foto vazia.'
            else:
                destino.write_bytes(conteudo)
                item['caminho'] = 'uploads/integracao/%s' % destino_nome
        except requests.RequestException as exc:
            item['erro'] = 'Não foi possível baixar a foto: %s' % exc
        salvas.append(item)
    return salvas


def aplicar_retorno(row, payload, origem, http_status=200):
    if not isinstance(payload, dict):
        payload = {}
    situacao_antes = (row.situacao or '')
    situacao = (payload.get('situacao') or '')[:40] or None
    if situacao:
        row.situacao = situacao
    if payload.get('recebido_em'):
        row.recebido_em_sgs = str(payload.get('recebido_em'))[:40]
    os_sgs = payload.get('os_sgs') if isinstance(payload.get('os_sgs'), dict) else {}
    if os_sgs.get('numero'):
        row.os_sgs = str(os_sgs.get('numero'))[:64]
    atendimento = payload.get('atendimento') if isinstance(payload.get('atendimento'), dict) else {}
    executores = atendimento.get('executado_por')
    if isinstance(executores, list):
        row.executado_por = ', '.join(str(nome) for nome in executores if nome)[:500] or None
    elif executores:
        row.executado_por = str(executores)[:500]
    concluido = _parse_iso(atendimento.get('concluido_em'))
    if concluido:
        row.concluido_em = concluido
    if atendimento.get('o_que_foi_feito'):
        row.o_que_foi_feito = str(atendimento.get('o_que_foi_feito'))[:4000]
    if atendimento.get('como_foi_feito'):
        row.como_foi_feito = str(atendimento.get('como_foi_feito'))[:4000]
    recusa = payload.get('recusa') if isinstance(payload.get('recusa'), dict) else {}
    if recusa.get('motivo'):
        row.recusa_motivo = str(recusa.get('motivo'))[:2000]
    if 'fotos_servico' in payload:
        fotos = baixar_fotos_servico(row.numero_os, payload.get('fotos_servico'))
        row.fotos_retorno_json = _cortar(json.dumps(fotos, ensure_ascii=False))
    row.payload_retorno_json = _cortar(json.dumps(payload, ensure_ascii=False))
    row.atualizado_em = now_brasilia()
    _registrar_evento(
        row,
        direcao='retorno',
        origem=origem,
        sucesso=True,
        http_status=http_status,
        evento=(payload.get('evento') or situacao or '')[:40],
        situacao=situacao,
        corpo=row.payload_retorno_json,
    )
    if (row.situacao or '') in _SITUACOES_FIM and situacao_antes not in _SITUACOES_FIM:
        _devolver_para_mesa(row)
        _avisar_gestor_retorno(row)


def _preencher_envio(row, chamado, usuario, quando, servico, meta, payload_auditoria):
    cliente = getattr(chamado, 'cliente', None)
    mesa = getattr(chamado, 'mesa', None)
    row.numero_os = numero_os_api(chamado.numero_chamado)
    row.setor = (setor_vai_integracao(chamado.setor_destino) or chamado.setor_destino or '')[:120]
    row.servico = servico
    row.data_atendimento = quando
    row.solicitante = ((cliente.nome if cliente else '') or (usuario.nome if usuario else ''))[:120] or None
    row.mesa = ((mesa.nome if mesa else '') or '')[:120] or None
    row.fotos_envio_json = _cortar(json.dumps(meta, ensure_ascii=False))
    row.payload_envio_json = _cortar(json.dumps(payload_auditoria, ensure_ascii=False))
    row.usuario_id = usuario.id if usuario else row.usuario_id
    row.atualizado_em = now_brasilia()


def enviar_encaminhamento(chamado, usuario, atendimento=None, origem='post'):
    """Grava o envio e chama o MeuSGS. Falha de rede não desfaz o encaminhamento local."""
    quando = now_brasilia()
    try:
        numero = numero_os_api(chamado.numero_chamado)
        setor = setor_vai_integracao(chamado.setor_destino) or (chamado.setor_destino or '')
        servico = montar_servico(chamado.encaminhamento_instrucoes, quando)
        if not servico.strip():
            raise IntegracaoErro('Informe o que precisa fazer.')
        fotos, meta = _fotos_para_envio(chamado, atendimento)
        cliente = getattr(chamado, 'cliente', None)
        mesa = getattr(chamado, 'mesa', None)
        payload = {
            'numero_os': numero,
            'setor': setor[:120],
            'servico': servico,
        }
        if cliente and cliente.nome:
            payload['solicitante'] = cliente.nome[:120]
        elif usuario and usuario.nome:
            payload['solicitante'] = usuario.nome[:120]
        if mesa and mesa.nome:
            payload['mesa_atendimento'] = mesa.nome[:120]
        if fotos:
            payload['fotos'] = fotos
        auditoria = _payload_sem_foto(payload)
        auditoria['data_atendimento'] = fmt_brasilia(quando)
    except IntegracaoErro as exc:
        return _falha_previa(chamado, usuario, quando, str(exc), origem)

    row = IntegracaoManutencao.query.filter_by(chamado_id=chamado.id).first()
    if row is None:
        row = IntegracaoManutencao(
            chamado_id=chamado.id,
            numero_os=numero,
            setor=setor[:120],
            enviado_em=quando,
        )
        db.session.add(row)
        db.session.flush()
    row.enviado_em = quando
    _preencher_envio(row, chamado, usuario, quando, servico, meta, auditoria)
    try:
        status, data = _http_json('POST', '/chamados', payload)
    except IntegracaoErro as exc:
        row.envio_ok = False
        row.envio_erro = str(exc)[:500]
        row.envio_http = None
        _registrar_evento(
            row, 'envio', origem, False, erro=str(exc), corpo=row.payload_envio_json,
        )
        db.session.commit()
        return {'ok': False, 'erro': str(exc), 'id': row.id}

    row.envio_http = status
    row.envio_ok = True
    row.envio_erro = None
    row.duplicado = bool(data.get('duplicado'))
    _registrar_evento(
        row,
        'envio',
        origem,
        True,
        http_status=status,
        evento='duplicado' if row.duplicado else 'aberto',
        situacao=(data.get('situacao') or '')[:40] or None,
        corpo=_cortar(json.dumps(_payload_sem_foto(data) if data.get('fotos') else data, ensure_ascii=False)),
    )
    if data.get('situacao') or data.get('os_sgs') or data.get('atendimento'):
        aplicar_retorno(row, data, origem='post', http_status=status)
    elif not row.situacao:
        row.situacao = 'aguardando_aceite'
    _marcar_aguardando_se_aberto(row)
    db.session.commit()
    return {
        'ok': True,
        'id': row.id,
        'duplicado': row.duplicado,
        'situacao': row.situacao,
        'numero_os': row.numero_os,
    }


def _falha_previa(chamado, usuario, quando, erro, origem):
    row = IntegracaoManutencao.query.filter_by(chamado_id=chamado.id).first()
    if row is None:
        try:
            numero = numero_os_api(getattr(chamado, 'numero_chamado', '') or 'OS')
        except IntegracaoErro:
            numero = 'OS'
        row = IntegracaoManutencao(
            chamado_id=chamado.id,
            numero_os=numero,
            setor=(getattr(chamado, 'setor_destino', None) or 'Obra')[:120],
            enviado_em=quando,
        )
        db.session.add(row)
        db.session.flush()
    row.envio_ok = False
    row.envio_erro = erro[:500]
    row.usuario_id = usuario.id if usuario else None
    row.atualizado_em = quando
    _registrar_evento(row, 'envio', origem, False, erro=erro)
    db.session.commit()
    return {'ok': False, 'erro': erro, 'id': row.id}


def consultar_registro(row):
    if not row or not row.numero_os:
        raise IntegracaoErro('Registro sem número de OS.')
    if not row.envio_ok:
        raise IntegracaoErro('Este envio ainda não foi aceito pelo MeuSGS.')
    status, data = _http_json('GET', '/chamados/' + row.numero_os)
    aplicar_retorno(row, data, origem='consulta', http_status=status)
    db.session.commit()
    return row


def consultar_pendentes(limite=30):
    linhas = (
        IntegracaoManutencao.query
        .filter(IntegracaoManutencao.envio_ok.is_(True))
        .filter(db.or_(
            IntegracaoManutencao.situacao.is_(None),
            ~IntegracaoManutencao.situacao.in_(tuple(_SITUACOES_FIM)),
        ))
        .order_by(IntegracaoManutencao.atualizado_em.asc())
        .limit(limite)
        .all()
    )
    ok = 0
    erros = []
    for row in linhas:
        try:
            consultar_registro(row)
            ok += 1
        except IntegracaoErro as exc:
            erros.append('%s: %s' % (row.numero_os, exc))
    return {'consultados': ok, 'erros': erros}


def receber_aviso(corpo, cabecalho, evento_cabecalho=None):
    if not assinatura_confere(corpo, cabecalho):
        raise IntegracaoErro('assinatura inválida')
    try:
        payload = json.loads(corpo.decode('utf-8') if isinstance(corpo, (bytes, bytearray)) else corpo)
    except (UnicodeError, ValueError, TypeError) as exc:
        raise IntegracaoErro('JSON inválido.') from exc
    if not isinstance(payload, dict):
        raise IntegracaoErro('JSON inválido.')
    numero = (payload.get('numero_os') or '').strip()
    if not numero:
        raise IntegracaoErro('numero_os ausente.')
    row = IntegracaoManutencao.query.filter_by(numero_os=numero).first()
    if row is None:
        raise LookupError(numero)
    if evento_cabecalho and not payload.get('evento'):
        payload['evento'] = evento_cabecalho
    aplicar_retorno(row, payload, origem='webhook', http_status=200)
    db.session.commit()
    return row


def texto_para_whatsapp(row):
    """Texto da OS para envio direto no WhatsApp."""
    linhas = ['OS %s' % (row.numero_os or '—')]
    if row.setor:
        linhas.append('Setor: %s' % row.setor)
    if row.solicitante:
        linhas.append('Solicitante: %s' % row.solicitante)
    if row.mesa:
        linhas.append('Mesa: %s' % row.mesa)
    if row.os_sgs:
        linhas.append('OS MeuSGS: %s' % row.os_sgs)
    situacao = rotulo_situacao(row.situacao, row.envio_ok)
    if situacao and situacao != '—':
        linhas.append('Situação: %s' % situacao)
    linhas.append('')
    linhas.append((row.servico or '').strip() or '—')
    if row.o_que_foi_feito:
        linhas.append('')
        linhas.append('O que foi feito: %s' % row.o_que_foi_feito.strip())
    if row.recusa_motivo:
        linhas.append('')
        linhas.append('Motivo da recusa: %s' % row.recusa_motivo.strip())
    return '\n'.join(linhas).strip()


def apagar_registro(row):
    """Remove o envio da tabela de auditoria. O chamado local permanece."""
    if row is None:
        return
    IntegracaoEvento.query.filter_by(integracao_id=row.id).delete(synchronize_session=False)
    db.session.delete(row)
    db.session.commit()


def listar_registros(busca='', situacao='', limite=200):
    from sqlalchemy.orm import joinedload

    consulta = IntegracaoManutencao.query.options(joinedload(IntegracaoManutencao.chamado))
    termo = (busca or '').strip()
    if termo:
        like = '%' + termo + '%'
        consulta = consulta.filter(db.or_(
            IntegracaoManutencao.numero_os.ilike(like),
            IntegracaoManutencao.os_sgs.ilike(like),
            IntegracaoManutencao.setor.ilike(like),
            IntegracaoManutencao.executado_por.ilike(like),
        ))
    if situacao == 'falha_envio':
        consulta = consulta.filter(IntegracaoManutencao.envio_ok.is_(False))
    elif situacao:
        consulta = consulta.filter(IntegracaoManutencao.situacao == situacao)
    return consulta.order_by(IntegracaoManutencao.id.desc()).limit(limite).all()


def fotos_envio(row):
    return _json_lista(row.fotos_envio_json)


def fotos_retorno(row):
    return _json_lista(row.fotos_retorno_json)


def eventos_de(row, limite=30):
    return (
        IntegracaoEvento.query.filter_by(integracao_id=row.id)
        .order_by(IntegracaoEvento.id.desc())
        .limit(limite)
        .all()
    )


def _resumo_retorno(row):
    linhas = ['Retorno da integração.']
    linhas.append('OS do outro sistema: %s' % (row.os_sgs or '—'))
    linhas.append('Técnico que executou: %s' % (row.executado_por or '—'))
    linhas.append('Data da execução: %s' % (fmt_brasilia(row.concluido_em) or '—'))
    if row.o_que_foi_feito:
        linhas.append('O que foi feito: %s' % row.o_que_foi_feito.strip())
    if row.recusa_motivo:
        linhas.append('Motivo: %s' % row.recusa_motivo.strip())
    return '\n'.join(linhas)


def texto_retorno_gestor(row):
    """WhatsApp do gestor da mesa: OS, técnico, data e a fila de volta."""
    chamado = row.chamado
    mesa = row.mesa or ''
    if not mesa and chamado is not None and getattr(chamado, 'mesa', None):
        mesa = chamado.mesa.nome or ''
    linhas = [
        '*Retorno da integração*',
        'Ticket: %s' % (row.numero_os or '—'),
        'OS do outro sistema: %s' % (row.os_sgs or '—'),
        'Técnico que executou: %s' % (row.executado_por or '—'),
        'Data da execução: %s' % (fmt_brasilia(row.concluido_em) or '—'),
    ]
    if mesa:
        linhas.append(
            'Voltou para a fila da mesa %s. Qualquer técnico dessa mesa pode atender.' % mesa
        )
    if row.o_que_foi_feito:
        linhas.append('O que foi feito: %s' % row.o_que_foi_feito.strip())
    if row.recusa_motivo:
        linhas.append('Motivo: %s' % row.recusa_motivo.strip())
    return '\n'.join(linhas)


def _garantir_mesa_envio(row, chamado):
    """A volta cai na mesa de quem enviou."""
    if getattr(chamado, 'mesa_id', None):
        return
    usuario_id = row.usuario_id or getattr(chamado, 'encaminhado_por_id', None)
    if not usuario_id:
        return
    tecnicos = ChamadoTecnico.query.filter_by(usuario_id=usuario_id, ativo=True).all()
    for tec in tecnicos:
        ids = list(tec.mesas_ids or [])
        if not ids:
            continue
        chamado.mesa_id = ids[0]
        if not row.mesa:
            mesa = next((m for m in (tec.mesas or []) if m and m.id == ids[0]), None)
            if mesa and mesa.nome:
                row.mesa = mesa.nome[:120]
        return


def _anexar_fotos_retorno(chamado, row):
    try:
        existentes = {foto.caminho for foto in chamado.fotos.all()}
    except Exception:
        existentes = set()
    for item in fotos_retorno(row):
        if not isinstance(item, dict):
            continue
        caminho = (item.get('caminho') or '').replace('\\', '/').strip()
        if not caminho or caminho in existentes or '..' in caminho:
            continue
        nome = (item.get('nome') or Path(caminho).name or 'confirmacao.jpg')[:200]
        db.session.add(ChamadoFoto(
            chamado_id=chamado.id,
            caminho=caminho[:255],
            nome_original=nome,
            filename=nome[:255],
            tipo=TIPO_FOTO_CONSERTO,
        ))
        existentes.add(caminho)


def _marcar_aguardando_se_aberto(row):
    chamado = row.chamado if row else None
    if chamado is None or status_fechado(chamado.status):
        return
    if (row.situacao or '') in _SITUACOES_FIM:
        return
    if chamado.status == STATUS_AGUARDANDO_INTEGRACAO:
        return
    chamado.status = STATUS_AGUARDANDO_INTEGRACAO
    chamado.atribuido_usuario_id = None
    chamado.atendente_id = None
    chamado.atendendo_em = None


def _devolver_para_mesa(row):
    """Retorno da integração volta para a fila da mesa, sem técnico exclusivo."""
    chamado = row.chamado if row else None
    if chamado is None or status_fechado(chamado.status):
        return
    _garantir_mesa_envio(row, chamado)
    mesa_nome = row.mesa or ''
    if not mesa_nome and getattr(chamado, 'mesa', None):
        mesa_nome = chamado.mesa.nome or ''
    chamado.status = 'Pendente'
    chamado.atribuido_usuario_id = None
    chamado.atendente_id = None
    chamado.atendendo_em = None
    chamado.retomar_toque_em = now_brasilia()
    chamado.setor_destino = None
    resumo = _resumo_retorno(row)
    notas = (chamado.atendimento_notas or '').strip()
    if resumo and resumo not in notas:
        chamado.atendimento_notas = (notas + '\n\n' + resumo).strip() if notas else resumo
    usuario_id = row.usuario_id or chamado.encaminhado_por_id or chamado.tecnico_id
    if usuario_id:
        db.session.add(ChamadoEncaminhamento(
            chamado_id=chamado.id,
            usuario_id=usuario_id,
            de_setor=(row.setor or 'Integração')[:40],
            para_setor=(mesa_nome or 'Mesa')[:40],
            notas=resumo,
            tipo=TIPO_HOP_DEVOLVER,
            status='Pendente',
        ))
        db.session.add(ChamadoAtendimento(
            chamado_id=chamado.id,
            usuario_id=usuario_id,
            o_que_foi_consertado=resumo,
            status='Pendente',
            pendencia_aberta=True,
        ))
    _anexar_fotos_retorno(chamado, row)


def gestores_da_mesa(mesa_id):
    """Só o gestor vinculado à mesa que enviou o atendimento."""
    if not mesa_id:
        return []
    from whatsapp_pesagem import normalizar_telefone, telefone_valido

    rows = (
        ChamadoTecnico.query
        .filter(
            ChamadoTecnico.ativo == True,  # noqa: E712
            ChamadoTecnico.funcao == 'gestor',
        )
        .all()
    )
    destinos = []
    vistos = set()
    for gestor in rows:
        if mesa_id not in set(gestor.mesas_ids or []):
            continue
        phone = normalizar_telefone(gestor.whatsapp)
        if not telefone_valido(phone) or phone in vistos:
            continue
        vistos.add(phone)
        destinos.append(gestor)
    return destinos


def _arquivo_foto(item):
    if not isinstance(item, dict):
        return None
    caminho = (item.get('caminho') or '').replace('\\', '/').lstrip('/')
    if not caminho or '..' in caminho:
        return None
    arquivo = _RAIZ_STATIC / caminho
    if not arquivo.is_file():
        return None
    return arquivo


def _avisar_gestor_retorno(row):
    try:
        from whatsapp_pesagem import send_whatsapp, send_whatsapp_imagem
    except Exception as exc:
        print('Falha ao avisar gestor da mesa no WhatsApp: %s' % exc)
        return
    chamado = row.chamado
    mesa_id = getattr(chamado, 'mesa_id', None) if chamado is not None else None
    texto = texto_retorno_gestor(row)
    fotos = []
    for item in fotos_retorno(row):
        arquivo = _arquivo_foto(item)
        if arquivo is not None:
            fotos.append((item, arquivo))
    for gestor in gestores_da_mesa(mesa_id):
        try:
            send_whatsapp(gestor.whatsapp, texto)
            for indice, (item, arquivo) in enumerate(fotos):
                nome = (item.get('nome') if isinstance(item, dict) else None) or arquivo.name
                caption = 'Foto de confirmação' if indice == 0 else ''
                send_whatsapp_imagem(gestor.whatsapp, arquivo.read_bytes(), nome, caption)
        except Exception as exc:
            print('Falha ao avisar gestor da mesa no WhatsApp: %s' % exc)


def alinhar_chamados_em_integracao():
    """Chamado já enviado e ainda sem retorno fica aguardando, fora do estouro."""
    linhas = (
        IntegracaoManutencao.query
        .filter(IntegracaoManutencao.envio_ok.is_(True))
        .filter(db.or_(
            IntegracaoManutencao.situacao.is_(None),
            ~IntegracaoManutencao.situacao.in_(tuple(_SITUACOES_FIM)),
        ))
        .all()
    )
    mudou = False
    for row in linhas:
        antes = row.chamado.status if row.chamado is not None else None
        _marcar_aguardando_se_aberto(row)
        if row.chamado is not None and row.chamado.status != antes:
            mudou = True
    if mudou:
        db.session.commit()
