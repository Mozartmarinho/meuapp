from flask import (
    Blueprint,
    Response,
    render_template,
    request,
    jsonify,
    redirect,
    url_for,
    flash,
    session,
    send_file,
)
from functools import wraps
from password_utils import generate_password_hash, check_password_hash
from models import (
    db,
    Chamado,
    ChamadoAvaliacao,
    Usuario,
    Cliente,
    Equipamento,
    EquipamentoPreventiva,
    EquipamentoTermo,
    RecursoGrupo,
    ChamadoSetor,
    ChamadoTecnico,
    ConfiguracaoEmail,
    ChamadoAtendimento,
    ChamadoEncaminhamento,
    ChamadoFoto,
    ChamadoConhecimento,
    MesaServico,
    ChamadoTecnicoMesa,
    SlaPrioridade,
    Contrato,
    ChamadoMensagem,
    ChamadoAutomacao,
    ChamadoRamal,
    ChamadoCamera,
    ChamadoPortao,
    ChamadoEstoque,
    ChamadoEstoqueUso,
    PermissaoMenu,
    ConhecimentoPasta,
    SetorFuncao,
    WhatsAppChamadoUsuario,
    now_brasilia,
    fmt_brasilia,
    TIPO_FOTO_CONSERTO,
    TIPO_FOTO_ENCAMINHAMENTO,
    TIPO_HOP_ENCAMINHAR,
    TIPO_HOP_DEVOLVER,
    TIPO_HOP_PECA,
    SETOR_COMPRAS,
    STATUS_AGUARDAR_PECA,
    STATUS_ENCAMINHADO,
    STATUS_AGUARDANDO_INTEGRACAO,
    STATUS_REAGENDADO,
    STATUS_DEVOLVIDO,
    STATUS_SILENCIA_TOQUE,
    STATUS_ATENDIDO,
    STATUS_FECHADOS,
    TIPO_SETOR_CHAMADOS,
    TIPO_SETOR_NUTRICAO,
    TIPOS_CONTRATO,
    FUNCOES_TECNICO,
    FUNCOES_TECNICO_KEYS,
    FUNCOES_MESA_MULTIPLA,
    FUNCOES_PODE_ATRIBUIR,
    CANAIS_MENSAGEM,
    CANAIS_ENVIO_LIVE,
    PASTA_CONHECIMENTO_PADRAO,
    status_fechado,
    normalizar_setor_chamado,
    normalizar_setor,
    listar_setores,
    listar_setores_detalhe,
    adicionar_setor,
    atualizar_setor,
    excluir_setor,
    sla_do_chamado,
    normalizar_prazo_execucao,
    prazo_execucao_do_chamado,
    mesas_ativas,
    mesa_padrao,
    resolver_mesa_id,
    aplicar_automacoes,
    parse_valor_faturamento,
    normalizar_prioridade,
    contrato_vigente,
    sla_horas_tipo_contrato,
    TICKET_PARADO_HORAS,
    TIPOS_RECURSO,
    FREQUENCIAS_PREVENTIVA,
    grupo_recurso_padrao,
    TIPOS_EQUIPAMENTO,
    acessorios_sugeridos,
    normalizar_tipo_eq,
)
from permissions_sistemas import (
    SISTEMAS,
    aplicar_permissoes_formulario,
    conceder_acesso_total,
    permissoes_efetivas,
    restringir_a_nutricao_portal,
)
from chamados_indicadores import calcular_indicadores
from sqlalchemy.orm import joinedload, selectinload
from sqlalchemy import func, or_, and_
from sqlalchemy.exc import IntegrityError
from datetime import date, datetime, timedelta
from collections import Counter
from pathlib import Path
from werkzeug.utils import secure_filename
import json
import os
import random
import re
import secrets
import string
import uuid

main = Blueprint('main', __name__)


def _http_cert_download_url() -> str:
    """URL HTTP (sem TLS) para baixar o .cer — evita aviso SSL no instalador."""
    host = (request.host or '127.0.0.1').split(':')[0]
    http_port = '80'
    if http_port == '80':
        return f'http://{host}/certificado.cer'
    return f'http://{host}:{http_port}/certificado.cer'


def _build_trust_installer_bat(cert_url: str) -> str:
    """Gera .bat que baixa o .cer público e importa no Current User\\Root."""
    safe_url = cert_url.replace('"', '').replace("'", '')
    # Passa pasta do .bat e URL como argumentos (-Args) para evitar expansão frágil.
    return rf'''@echo off
setlocal EnableExtensions
title Instalar certificado local - Sao Geraldo
echo.
echo ========================================
echo  Instalar certificado HTTPS (local)
echo ========================================
echo.
echo Este script importa APENAS o certificado PUBLICO no
echo store do usuario atual (Autoridades Raiz Confiaveis).
echo O navegador NAO instala isso sozinho — voce precisa
echo executar este arquivo (pode aparecer aviso do SmartScreen).
echo.
echo URL do certificado: {safe_url}
echo.

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "& {{ param([string]$Dir,[string]$CertUrl); $ErrorActionPreference='Stop'; $beside=Join-Path $Dir 'sao-geraldo-local.cer'; if (Test-Path -LiteralPath $beside) {{ $p=$beside; Write-Host ('Usando: '+$p) }} else {{ $p=Join-Path $env:TEMP 'sao-geraldo-local.cer'; Write-Host ('Baixando de '+$CertUrl+' ...'); Invoke-WebRequest -Uri $CertUrl -OutFile $p -UseBasicParsing }}; $cert=New-Object System.Security.Cryptography.X509Certificates.X509Certificate2((Resolve-Path -LiteralPath $p)); $store=New-Object System.Security.Cryptography.X509Certificates.X509Store('Root','CurrentUser'); $store.Open('ReadWrite'); try {{ if ($store.Certificates | Where-Object {{ $_.Thumbprint -eq $cert.Thumbprint }}) {{ Write-Host ('Ja confiavel: '+$cert.Thumbprint) }} else {{ $store.Add($cert); Write-Host ('Importado em CurrentUser\\Root: '+$cert.Thumbprint) }} }} finally {{ $store.Close() }}; Write-Host ('Subject: '+$cert.Subject); Write-Host 'Feche e reabra o Chrome/Edge, depois abra o site em HTTPS.' }}" ^
  "%~dp0" "{safe_url}"

if errorlevel 1 (
  echo.
  echo FALHA. Baixe sao-geraldo-local.cer em /instalar-certificado,
  echo coloque na mesma pasta deste .bat e execute de novo.
  echo Ou use o metodo manual: clique duplo no .cer -^> Usuario atual
  echo -^> Autoridades de Certificacao Raiz Confiaveis.
  pause
  exit /b 1
)

echo.
echo Pronto. Reinicie o navegador para o aviso sumir.
pause
endlocal
'''

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Por favor, faça login para acessar esta página.', 'error')
            return redirect(url_for('main.login'))
        return f(*args, **kwargs)
    return decorated_function


_CHAMADOS_ENDPOINT_MENUS = {
    'main.dashboard': 'dashboard',
    'main.listar_chamados': 'chamados',
    'main.ver_chamado': 'chamados',
    'main.novo_chamado': 'novo_chamado',
    'main.editar_chamado': 'chamados',
    'main.listar_clientes': 'clientes',
    'main.novo_cliente': 'clientes',
    'main.editar_cliente': 'clientes',
    'main.tecnicos': 'tecnicos',
    'main.adicionar_chamado_setor': 'tecnicos',
    'main.toggle_chamado_setor': 'tecnicos',
    'main.adicionar_chamado_tecnico': 'tecnicos',
    'main.editar_chamado_tecnico': 'tecnicos',
    'main.excluir_chamado_tecnico': 'tecnicos',
    'main.listar_equipamentos': 'equipamentos',
    'main.novo_equipamento': 'equipamentos',
    'main.editar_equipamento': 'equipamentos',
    'main.api_equipamentos': 'equipamentos',
    'main.api_equipamento': 'equipamentos',
    'main.api_equipamento_preventiva': 'equipamentos',
    'main.api_equipamento_termo': 'equipamentos',
    'main.api_equipamento_termo_enviar': 'equipamentos',
    'main.imprimir_termo_equipamento': 'equipamentos',
    'main.api_equipamentos_cronograma': 'equipamentos',
    'main.adicionar_setor_equipamento': 'equipamentos',
    'main.toggle_setor_equipamento': 'equipamentos',
    'main.cameras': 'cameras',
    'main.adicionar_camera': 'cameras',
    'main.editar_camera': 'cameras',
    'main.excluir_camera': 'cameras',
    'main.adicionar_setor_camera': 'cameras',
    'main.toggle_setor_camera': 'cameras',
    'main.portoes': 'portoes',
    'main.adicionar_portao': 'portoes',
    'main.editar_portao': 'portoes',
    'main.excluir_portao': 'portoes',
    'main.adicionar_setor_portao': 'portoes',
    'main.toggle_setor_portao': 'portoes',
    'main.estoque': 'estoque',
    'main.api_estoque': 'estoque',
    'main.adicionar_estoque': 'estoque',
    'main.editar_estoque': 'estoque',
    'main.excluir_estoque': 'estoque',
    'main.recursos': 'recursos',
    'main.ver_recurso': 'recursos',
    'main.salvar_grupo_recurso': 'recursos',
    'main.api_recursos_por_cliente': 'novo_chamado',
    'main.relatorios': 'relatorios',
    'main.relatorio_gestao': 'relatorios',
    'main.relatorio_item': 'relatorios',
    'main.contratos': 'contratos',
    'main.salvar_contrato': 'contratos',
    'main.excluir_contrato': 'contratos',
    'main.agenda': 'agenda',
    'main.conhecimentos': 'conhecimentos',
    'main.novo_conhecimento': 'conhecimentos',
    'main.ver_conhecimento': 'conhecimentos',
    'main.nova_pasta_conhecimento': 'conhecimentos',
    'main.excluir_conhecimento': 'conhecimentos',
    'main.automacoes': 'automacoes',
    'main.whatsapp_mensagem': 'whatsapp_mensagem',
    'main.api_chamados_whatsapp_status': 'whatsapp_mensagem',
    'main.api_chamados_whatsapp_config': 'whatsapp_mensagem',
    'main.api_chamados_whatsapp_usuario': 'whatsapp_mensagem',
    'main.auditoria': 'auditoria',
    'main.mensagem_chamado': 'chamados',
    'main.atualizar_mesa_chamado': 'chamados',
}

ESTAGIOS_TICKET = (
    ('pendente', 'Pendente', ('Pendente',)),
    ('aguardando', 'Aguardando Cliente', (STATUS_AGUARDAR_PECA,)),
    ('reagendado', 'Reagendado', (STATUS_REAGENDADO,)),
    ('atendimento', 'Em Atendimento', ('Em Andamento',)),
    ('desenvolvimento', 'Em Desenvolvimento', (STATUS_ENCAMINHADO, STATUS_DEVOLVIDO)),
    ('integracao', 'Aguardando retorno integração', (STATUS_AGUARDANDO_INTEGRACAO,)),
)


@main.before_request
def _checar_permissao_menu_chamados():
    menu_key = _CHAMADOS_ENDPOINT_MENUS.get(request.endpoint)
    if not menu_key:
        return None
    if 'user_id' not in session:
        return None
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_sistema('chamados'):
        flash('Você não tem permissão para o Sistema de Gestão de Chamados.', 'error')
        return redirect(url_for('main.inicio'))
    if user.tem_menu('chamados', menu_key):
        return None
    if menu_key in ('recursos', 'equipamentos') and (
        user.tem_menu('chamados', 'recursos') or user.tem_menu('chamados', 'equipamentos')
    ):
        return None
    if request.endpoint == 'main.dashboard' and any(
        user.tem_menu('chamados', k) for k in ('chats', 'recursos')
    ):
        return None
    if (request.path or '').startswith('/api/'):
        return jsonify({'ok': False, 'error': 'Você não tem permissão para acessar esta aba.'}), 403
    flash('Você não tem permissão para acessar esta aba.', 'error')
    return redirect(url_for('main.inicio'))


def _parse_data_compra(valor):
    raw = (valor or '').strip()
    if not raw:
        return None
    for fmt in ('%Y-%m-%d', '%d/%m/%Y'):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def _clientes_para_chamados():
    """Clientes habilitados para Gestão de Chamados."""
    return (
        Cliente.query.filter(
            db.or_(Cliente.habilitado_chamados.is_(True), Cliente.habilitado_chamados.is_(None))
        )
        .order_by(Cliente.nome.asc())
        .all()
    )


def _vincular_equipamento_chamado(chamado, form, cliente_id):
    """Grava patrimônio, nome e FK a partir do cadastro de equipamentos."""
    eq_id_raw = (form.get('equipamento_id') or '').strip()
    codigo = (form.get('patrimonio') or '').strip()
    nome_form = (form.get('equipamento') or '').strip()
    eq = None
    if eq_id_raw.isdigit():
        eq = Equipamento.query.filter_by(id=int(eq_id_raw), cliente_id=cliente_id).first()
    if not eq and codigo:
        eq = Equipamento.query.filter_by(patrimonio=codigo, cliente_id=cliente_id).first()
        if not eq:
            eq = Equipamento.query.filter_by(patrimonio=codigo).first()
    if eq:
        chamado.equipamento_id = eq.id
        chamado.patrimonio = eq.patrimonio
        chamado.equipamento = eq.nome_equipamento
        chamado.prazo_execucao_horas = eq.prazo_execucao_horas
        return
    chamado.equipamento_id = None
    chamado.patrimonio = codigo or None
    chamado.equipamento = nome_form or None
    chamado.prazo_execucao_horas = None

def gerar_numero_chamado():
    """Gera um número único para o chamado"""
    prefixo = "OS"
    numero = ''.join(random.choices(string.digits, k=6))
    return f"{prefixo}{numero}"


_FOTO_EXTS = {'.jpg', '.jpeg', '.png', '.webp', '.gif'}
_UPLOAD_CHAMADOS = Path(__file__).resolve().parent / 'static' / 'uploads' / 'chamados'


def _setor_usuario(usuario):
    return normalizar_setor_chamado(getattr(usuario, 'setor', None) if usuario else '')


def _tecnico_vinculado(usuario):
    """Técnico ativo ligado ao acesso (usuario_id ou e-mail)."""
    if not usuario or not getattr(usuario, 'id', None):
        return None
    try:
        email = _normalizar_email(getattr(usuario, 'email', None))
        conds = [ChamadoTecnico.usuario_id == usuario.id]
        if email:
            conds.append(func.lower(ChamadoTecnico.email) == email)
        return (
            ChamadoTecnico.query
            .filter(
                ChamadoTecnico.ativo == True,  # noqa: E712
                or_(*conds),
            )
            .order_by(ChamadoTecnico.id.asc())
            .first()
        )
    except Exception:
        return None


FUNCOES_CAMPANHA_TICKET = frozenset({'tecnico', 'supervisor', 'gestor'})
FUNCOES_CAMPANHA_PREVENTIVA = FUNCOES_CAMPANHA_TICKET | {'assistente'}
CAMPANHA_TICKET_JANELA_MIN = 30
STATUS_CAMPANHA_AGUARDANDO = 'Pendente'
STATUS_EM_ANDAMENTO = 'Em Andamento'
CAMPANHA_SESSAO_ATEND_MIN = 15


def _eh_tecnico_do_sistema(usuario):
    """Usuário cadastrado em Técnicos (ou gestor) — vê a fila de tickets abertos."""
    return bool(_tecnico_vinculado(usuario) or _eh_gestor(usuario))


def _registros_tecnico_usuario(usuario):
    """Cadastros ativos em Técnicos ligados ao acesso (usuario_id ou e-mail)."""
    if not usuario or not getattr(usuario, 'id', None):
        return []
    try:
        email = _normalizar_email(getattr(usuario, 'email', None))
        conds = [ChamadoTecnico.usuario_id == usuario.id]
        if email:
            conds.append(func.lower(ChamadoTecnico.email) == email)
        return (
            ChamadoTecnico.query
            .filter(
                ChamadoTecnico.ativo == True,  # noqa: E712
                or_(*conds),
            )
            .all()
        )
    except Exception:
        return []


def _chamado_e_preventiva(chamado):
    desc = (getattr(chamado, 'descricao', None) or '').lstrip()
    return desc.startswith('Preventiva:')


def _funcoes_toque(chamado):
    if _chamado_e_preventiva(chamado):
        return FUNCOES_CAMPANHA_PREVENTIVA
    return FUNCOES_CAMPANHA_TICKET


def _funcao_campanha(tecnico, chamado=None):
    funcao = (getattr(tecnico, 'funcao', None) or 'tecnico').strip().lower()
    return funcao in _funcoes_toque(chamado)


def _mesas_ids_tecnico(tecnico):
    try:
        return {m.id for m in (tecnico.mesas or []) if m is not None and getattr(m, 'id', None)}
    except Exception:
        return set()


def _recebe_campanha_ticket(usuario):
    """Técnico, supervisor, gestor ou assistente com mesa pode ouvir o toque.

    Assistente só entra na campanha de ticket aberto pela preventiva.
    """
    if not usuario:
        return False
    for tec in _registros_tecnico_usuario(usuario):
        funcao = (getattr(tec, 'funcao', None) or 'tecnico').strip().lower()
        if funcao in FUNCOES_CAMPANHA_PREVENTIVA and _mesas_ids_tecnico(tec):
            return True
    return False


def _mesa_id_toque(chamado):
    """Preventiva toca na mesa do tipo do equipamento, mesmo se o ticket ficou na mesa errada."""
    if not chamado:
        return None
    if _chamado_e_preventiva(chamado):
        eq = getattr(chamado, 'equipamento_cadastro', None)
        if eq is None and getattr(chamado, 'equipamento_id', None):
            eq = Equipamento.query.get(chamado.equipamento_id)
        if eq is not None:
            from equipamento_service import mesa_preventiva_equipamento
            mesa = mesa_preventiva_equipamento(eq)
            if mesa:
                return mesa.id
    return getattr(chamado, 'mesa_id', None)


def _usuario_toca_mesa(usuario, mesa_id, chamado=None):
    """Toque só para quem está na mesa do ticket.

    Ticket comum: técnico, supervisor e gestor.
    Preventiva: também o assistente da mesa do tipo do equipamento.
    Atribuído a um técnico: o toque fica só com esse técnico.
    """
    if not usuario:
        return False
    if chamado is not None:
        atribuido = getattr(chamado, 'atribuido_usuario_id', None)
        if atribuido:
            return atribuido == usuario.id
        mesa_id = _mesa_id_toque(chamado)
    if not mesa_id:
        return False
    for tec in _registros_tecnico_usuario(usuario):
        if not _funcao_campanha(tec, chamado):
            continue
        if mesa_id in _mesas_ids_tecnico(tec):
            return True
    return False


def _nome_atendente(chamado):
    att = getattr(chamado, 'atendente', None)
    if att and att.nome:
        return att.nome
    atendente_id = getattr(chamado, 'atendente_id', None)
    if not atendente_id:
        return ''
    user = Usuario.query.get(atendente_id)
    return (user.nome if user else '') or 'outro técnico'


def _pode_tomar_chamado(chamado, user):
    """Só o técnico que já atendeu (ou admin) assume o ticket."""
    if not user:
        return False
    gestor = _gestor_de_chamados(user)
    atribuido = getattr(chamado, 'atribuido_usuario_id', None)
    if atribuido and atribuido != user.id and not gestor:
        return False
    atendente_id = getattr(chamado, 'atendente_id', None)
    if not atendente_id:
        return True
    if atendente_id == user.id:
        return True
    return gestor


def _gestor_de_chamados(user):
    """Admin, gestor ou supervisor: pode atender ou reencaminhar o chamado de outro técnico."""
    return _eh_gestor(user) or _ve_todos_tickets(user)


def _bloqueio_atendimento(chamado, user):
    if _pode_tomar_chamado(chamado, user):
        return None
    nome = _nome_atendente(chamado) or 'outro técnico'
    return 'Este chamado já está com %s. Outro técnico não pode atender.' % nome


def _marcar_inicio_atendimento(chamado):
    """Grava data e hora da primeira vez que alguém atende. Não apaga depois."""
    if not getattr(chamado, 'data_inicio_atendimento', None):
        chamado.data_inicio_atendimento = now_brasilia()


def _marcar_conclusao(chamado):
    """Grava data e hora em que o ticket foi finalizado."""
    if status_fechado(chamado.status) and not chamado.data_conclusao:
        chamado.data_conclusao = now_brasilia()


def _ultimo_atendimento_id(chamado):
    ultimo = (
        db.session.query(func.max(ChamadoAtendimento.id))
        .filter(ChamadoAtendimento.chamado_id == chamado.id)
        .scalar()
    )
    return int(ultimo or 0)


def _assumir_chamado(chamado, user):
    """Atribui o chamado ao técnico e entra em atendimento (o toque para).

    Se já foi encaminhado a um técnico, o vínculo permanece com ele.
    """
    veio_da_mesa = (
        not getattr(chamado, 'atendente_id', None)
        and not getattr(chamado, 'atribuido_usuario_id', None)
    )
    atribuido = getattr(chamado, 'atribuido_usuario_id', None)
    chamado.atendente_id = atribuido or user.id
    chamado.atendendo_em = now_brasilia()
    chamado.retomar_toque_em = None
    chamado.abertura_atendimento_id = (
        _ultimo_atendimento_id(chamado) if veio_da_mesa else None
    )
    _marcar_inicio_atendimento(chamado)
    if (chamado.status or '') == STATUS_CAMPANHA_AGUARDANDO:
        chamado.status = STATUS_EM_ANDAMENTO
    db.session.commit()


def _deve_devolver_a_mesa(chamado):
    """Aberto da mesa e fechado sem gravar atendimento."""
    base = getattr(chamado, 'abertura_atendimento_id', None)
    if base is None or getattr(chamado, 'atribuido_usuario_id', None):
        return False
    if status_fechado(chamado.status):
        return False
    if (chamado.status or '') not in (STATUS_EM_ANDAMENTO, STATUS_CAMPANHA_AGUARDANDO):
        return False
    return _ultimo_atendimento_id(chamado) == int(base or 0)


def _liberar_sessao_atendimento(chamado, user):
    """Sai sem finalizar.

    Puxou da mesa e não gravou nada: o chamado volta para a mesa e o toque
    recomeça para os técnicos dela. Se já alterou, ou o chamado já era dele,
    permanece com quem atendeu.
    """
    if not user or not getattr(chamado, 'atendente_id', None):
        return True
    atribuido = getattr(chamado, 'atribuido_usuario_id', None)
    if chamado.atendente_id != user.id:
        if not (atribuido and _pode_tomar_chamado(chamado, user)):
            return False
        chamado.atendendo_em = None
        chamado.abertura_atendimento_id = None
        chamado.atendente_id = atribuido
        # O gestor só olhou ou gravou: o toque volta para o técnico atribuído.
        if not status_fechado(chamado.status) and (chamado.status or '') == STATUS_EM_ANDAMENTO:
            chamado.status = STATUS_CAMPANHA_AGUARDANDO
        db.session.commit()
        return True
    chamado.atendendo_em = None
    devolver = _deve_devolver_a_mesa(chamado)
    chamado.abertura_atendimento_id = None
    if devolver:
        chamado.atendente_id = None
        if not status_fechado(chamado.status):
            chamado.status = STATUS_CAMPANHA_AGUARDANDO
        chamado.retomar_toque_em = now_brasilia()
        db.session.commit()
        return True
    if not status_fechado(chamado.status) and (chamado.status or '') == STATUS_EM_ANDAMENTO:
        chamado.status = STATUS_CAMPANHA_AGUARDANDO
    db.session.commit()
    return True


def _tecnico_com_email_vinculado(usuario):
    """Técnico só vale para o cumprimento se o cadastro tiver e-mail."""
    tecnico = _tecnico_vinculado(usuario)
    if not tecnico or not _normalizar_email(getattr(tecnico, 'email', None)):
        return None
    return tecnico


def _primeiro_nome(usuario):
    """Nome do técnico (se houver e-mail) ou o nome cadastrado em Acessos."""
    tecnico = _tecnico_com_email_vinculado(usuario)
    nome_tec = (getattr(tecnico, 'nome', None) or '').strip() if tecnico else ''
    if nome_tec:
        return nome_tec.split()[0]
    nome = (getattr(usuario, 'nome', None) or '').strip()
    return nome.split()[0] if nome else 'olá'


def _nome_tecnico_aviso(usuario):
    """Nome completo do técnico para aviso de finalização."""
    tec = _tecnico_vinculado(usuario)
    nome = (getattr(tec, 'nome', None) or '').strip() if tec else ''
    if nome:
        return nome
    return (getattr(usuario, 'nome', None) or '').strip() or 'técnico'


def _ve_todos_tickets(usuario):
    """Supervisor e gestor enxergam todos os tickets, de qualquer mesa."""
    if not usuario:
        return False
    for tec in _registros_tecnico_usuario(usuario):
        funcao = (getattr(tec, 'funcao', None) or '').strip().lower()
        if funcao in ('supervisor', 'gestor'):
            return True
    return False


def usuario_pode_atribuir_chamado(usuario):
    """Técnico ou assistente com a permissão marcada no cadastro.

    O gestor sempre pode reencaminhar o chamado para outro técnico.
    """
    if not usuario:
        return False
    try:
        for tec in _registros_tecnico_usuario(usuario):
            funcao = (getattr(tec, 'funcao', None) or '').strip().lower()
            if funcao == 'gestor':
                return True
            if funcao in FUNCOES_PODE_ATRIBUIR and bool(getattr(tec, 'pode_atribuir', False)):
                return True
    except Exception:
        db.session.rollback()
    return False


def _restricao_atribuicao(user):
    """Chamado atribuído sai da fila de quem não é o técnico escolhido."""
    return or_(
        Chamado.atribuido_usuario_id.is_(None),
        Chamado.atribuido_usuario_id == user.id,
    )


def _filtro_chamados_usuario(user):
    """Tickets visíveis: os que o usuário abriu e os abertos das mesas dele.

    Supervisor e gestor veem todos. Quem tem mesa cadastrada não vê
    pendências das outras mesas, mesmo sendo admin.
    Chamado atribuído a um técnico só permanece na fila desse técnico
    (quem abriu o chamado continua vendo o próprio ticket).
    """
    restricao = _restricao_atribuicao(user)
    conds = [Chamado.tecnico_id == user.id]
    conds.append(Chamado.atribuido_usuario_id == user.id)
    setor = _setor_usuario(user)
    if setor:
        conds.append(and_(
            Chamado.setor_destino == setor,
            ~Chamado.status.in_(STATUS_FECHADOS),
            restricao,
        ))
    if _eh_tecnico_do_sistema(user):
        abertos = ~Chamado.status.in_(STATUS_FECHADOS)
        mesas = _mesas_tecnico_usuario(user)
        if mesas:
            conds.append(and_(
                abertos,
                or_(Chamado.mesa_id.in_(list(mesas)), Chamado.mesa_id.is_(None)),
                restricao,
            ))
        else:
            conds.append(and_(abertos, restricao))
    return or_(*conds)


def _estagio_do_status(status):
    for key, label, statuses in ESTAGIOS_TICKET:
        if status in statuses:
            return key, label
    if status_fechado(status):
        return 'fechado', 'Fechado'
    return 'pendente', 'Pendente'


def _titulo_chamado(chamado):
    desc = (chamado.descricao or '').strip().replace('\n', ' ')
    if desc:
        return desc[:80] + ('…' if len(desc) > 80 else '')
    return chamado.tipo_servico or chamado.numero_chamado


def _url_detalhe_chamado(chamado_id):
    try:
        return url_for('main.ver_chamado', id=chamado_id, _external=True)
    except Exception:
        host = request.host or '127.0.0.1'
        scheme = 'https' if request.is_secure else 'http'
        return f'{scheme}://{host}/chamados/{chamado_id}'


def _fmt_dt(valor):
    if not valor:
        return '—'
    return valor.strftime('%d/%m/%Y %H:%M')


def _avisar_abertura_ticket(chamado, opener):
    """E-mail VISUALIZAÇÃO DE TICKET só para quem abriu. Não derruba a criação."""
    dest = (getattr(opener, 'email', None) or '').strip()
    if not dest:
        flash('Ticket criado. Sem e-mail no seu cadastro; visualização não enviada.', 'info')
        return
    try:
        from email_service import smtp_configurado, enviar_visualizacao_ticket
        if not smtp_configurado():
            print('SMTP não configurado; e-mail de visualização de ticket não enviado.')
            return
        enviar_visualizacao_ticket(chamado, opener, _url_detalhe_chamado(chamado.id))
    except Exception as exc:
        print(f'Falha ao enviar visualização de ticket: {exc}')


def _avisar_abertura_whatsapp(chamado):
    """WhatsApp para supervisores e gestores cadastrados. Não derruba a criação."""
    try:
        from whatsapp_chamados import notificar_abertura_chamado
        notificar_abertura_chamado(chamado)
    except Exception as exc:
        print(f'Falha ao enviar WhatsApp de abertura de ticket: {exc}')


def montar_texto_finalizacao(chamado, tecnico_nome, hora, o_que_foi_feito):
    numero = (getattr(chamado, 'numero_chamado', None) or '').strip() or 'chamado'
    feito = (o_que_foi_feito or '').strip() or 'Não informado.'
    return (
        'Chamado %s foi finalizado.\n\n'
        'Técnico: %s\n'
        'Horário: %s\n'
        'O que foi feito: %s'
        % (numero, tecnico_nome or 'técnico', hora or '—', feito)
    )


def montar_texto_reagendamento(chamado, tecnico_nome, hora, data_nova, observacao):
    numero = (getattr(chamado, 'numero_chamado', None) or '').strip() or 'chamado'
    dia = data_nova.strftime('%d/%m/%Y') if data_nova else '—'
    linhas = [
        'Chamado %s foi reagendado.' % numero,
        '',
        'Nova data: %s' % dia,
        'Técnico: %s' % (tecnico_nome or 'técnico'),
        'Horário do aviso: %s' % (hora or '—'),
    ]
    obs = (observacao or '').strip()
    if obs:
        linhas.append('Observação: %s' % obs)
    return '\n'.join(linhas)


def _html_texto(valor):
    return (
        (valor or '')
        .replace('&', '&amp;')
        .replace('<', '&lt;')
        .replace('>', '&gt;')
        .replace('\n', '<br>')
    )


def _canal_abertura_chamado(chamado):
    canal = (getattr(chamado, 'canal_abertura', None) or '').strip()
    if canal:
        return canal
    obs = (getattr(chamado, 'observacoes', None) or '').lower()
    if 'whatsapp' in obs:
        return 'WhatsApp'
    try:
        if ChamadoMensagem.query.filter_by(chamado_id=chamado.id, origem='whatsapp').first():
            return 'WhatsApp'
    except Exception:
        pass
    return 'E-mail'


def _contato_abertura_chamado(chamado, canal):
    contato = (getattr(chamado, 'contato_abertura', None) or '').strip()
    if contato:
        return contato
    if canal == 'WhatsApp':
        desc = getattr(chamado, 'descricao', None) or ''
        match = re.search(r'Telefone:\s*([+\d][\d\s\-()]{7,24})', desc)
        if match:
            return ''.join(ch for ch in match.group(1) if ch.isdigit())
        return ''
    opener = getattr(chamado, 'tecnico', None)
    return (getattr(opener, 'email', None) or '').strip() if opener else ''


def _enviar_aviso_solicitante(chamado, tecnico, texto, assunto, html, enviar_wa=None, enviar_mail=None):
    """Avisa quem abriu, no mesmo canal da abertura. Não derruba a ação."""
    if not chamado:
        return {'ok': False, 'skipped': True}
    canal = _canal_abertura_chamado(chamado)
    enviado = False
    erro = None
    contato = _contato_abertura_chamado(chamado, canal)
    try:
        if canal == 'WhatsApp':
            sender = enviar_wa
            if sender is None:
                from whatsapp_pesagem import send_whatsapp
                sender = send_whatsapp
            if not contato:
                erro = 'Ticket WhatsApp sem telefone do solicitante.'
            else:
                result = sender(contato, texto)
                enviado = bool(result and result.get('ok'))
                if not enviado:
                    erro = (result or {}).get('error') or 'Falha no envio WhatsApp'
                else:
                    try:
                        from models import WhatsAppChamadoLog
                        wa_user = WhatsAppChamadoUsuario.query.filter_by(telefone=contato).first()
                        db.session.add(WhatsAppChamadoLog(
                            usuario_id=wa_user.id if wa_user else None,
                            telefone=contato,
                            direcao='out',
                            texto=texto[:4000],
                        ))
                    except Exception:
                        pass
        elif canal == 'E-mail':
            dest = contato if '@' in (contato or '') else ''
            if not dest:
                erro = 'Quem abriu o chamado não tem e-mail.'
            else:
                sender = enviar_mail
                if sender is None:
                    from email_service import smtp_configurado, enviar_email
                    if not smtp_configurado():
                        erro = 'SMTP não configurado'
                    else:
                        sender = enviar_email
                if sender and not erro:
                    sender(dest, assunto, texto, html)
                    enviado = True
        db.session.add(ChamadoMensagem(
            chamado_id=chamado.id,
            usuario_id=getattr(tecnico, 'id', None),
            texto=texto,
            canal=canal if canal in CANAIS_MENSAGEM else 'Chat',
            visivel_cliente=True,
            enviada=enviado,
            origem='sistema',
        ))
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        erro = str(exc)
        print(f'Falha ao avisar solicitante do ticket: {exc}')
    if erro and not enviado:
        print(f'Aviso ao solicitante não enviado ({canal}): {erro}')
    return {'ok': enviado, 'canal': canal, 'erro': erro, 'texto': texto}


def _avisar_finalizacao_ticket(chamado, tecnico, o_que_foi_feito, enviar_wa=None, enviar_mail=None, agora=None):
    """Avisa quem abriu, no mesmo canal da abertura. Não derruba a finalização."""
    if not chamado:
        return {'ok': False, 'skipped': True}
    hora = fmt_brasilia(agora or now_brasilia(), '%d/%m/%Y %H:%M')
    nome = _nome_tecnico_aviso(tecnico)
    texto = montar_texto_finalizacao(chamado, nome, hora, o_que_foi_feito)
    from chamados_avaliacao import (
        garantir_avaliacao,
        pedido_avaliacao_texto,
        preparar_etapa_whatsapp,
        telefone_do_chamado,
    )
    canal = _canal_abertura_chamado(chamado)
    contato = _contato_abertura_chamado(chamado, canal)
    fone = telefone_do_chamado(chamado, canal, contato)
    avaliacao = garantir_avaliacao(
        chamado,
        fone,
        tecnico_id=getattr(chamado, 'atendente_id', None) or getattr(tecnico, 'id', None),
    )
    link = _link_avaliacao(avaliacao.token) if avaliacao else ''
    extra = pedido_avaliacao_texto(link)
    texto = texto + '\n' + extra
    html = (
        '<p>Chamado <strong>%s</strong> foi finalizado.</p>'
        '<p><strong>Técnico:</strong> %s<br>'
        '<strong>Horário:</strong> %s</p>'
        '<p><strong>O que foi feito:</strong><br>%s</p>'
        '<p>O chamado está sendo encerrado. Avalie o atendimento:</p>'
        '<p>1 Péssimo · 2 Ruim · 3 Bom · 4 Muito bom · 5 Excelente</p>'
        % (
            _html_texto(chamado.numero_chamado or ''),
            _html_texto(nome),
            _html_texto(hora),
            _html_texto(o_que_foi_feito or 'Não informado.'),
        )
    )
    if link:
        html += '<p><a href="%s">Avaliar atendimento</a></p>' % _html_texto(link)
    resultado = _enviar_aviso_solicitante(
        chamado,
        tecnico,
        texto,
        'Ticket %s finalizado' % (chamado.numero_chamado or ''),
        html,
        enviar_wa=enviar_wa,
        enviar_mail=enviar_mail,
    )
    if fone and canal != 'WhatsApp':
        try:
            sender = enviar_wa
            if sender is None:
                from whatsapp_pesagem import send_whatsapp
                sender = send_whatsapp
            sender(fone, texto)
        except Exception as exc:
            print(f'Falha ao enviar avaliação por WhatsApp: {exc}')
    if fone:
        try:
            preparar_etapa_whatsapp(fone)
        except Exception as exc:
            print(f'Falha ao preparar resposta de avaliação: {exc}')
    return resultado


def _link_avaliacao(token):
    if not token:
        return ''
    try:
        return url_for('main.avaliar_atendimento', token=token, _external=True)
    except Exception:
        return '/avaliar/%s' % token


def _avisar_reagendamento_ticket(chamado, tecnico, observacao=None, enviar_wa=None, enviar_mail=None, agora=None):
    """Avisa quem abriu que o chamado foi reagendado."""
    if not chamado:
        return {'ok': False, 'skipped': True}
    hora = fmt_brasilia(agora or now_brasilia(), '%d/%m/%Y %H:%M')
    nome = _nome_tecnico_aviso(tecnico)
    dia = chamado.data_reagendamento
    texto = montar_texto_reagendamento(chamado, nome, hora, dia, observacao)
    dia_txt = dia.strftime('%d/%m/%Y') if dia else '—'
    html = (
        '<p>Chamado <strong>%s</strong> foi reagendado.</p>'
        '<p><strong>Nova data:</strong> %s<br>'
        '<strong>Técnico:</strong> %s<br>'
        '<strong>Horário do aviso:</strong> %s</p>'
        % (
            _html_texto(chamado.numero_chamado or ''),
            _html_texto(dia_txt),
            _html_texto(nome),
            _html_texto(hora),
        )
    )
    obs = (observacao or '').strip()
    if obs:
        html += '<p><strong>Observação:</strong><br>%s</p>' % _html_texto(obs)
    return _enviar_aviso_solicitante(
        chamado,
        tecnico,
        texto,
        'Ticket %s reagendado' % (chamado.numero_chamado or ''),
        html,
        enviar_wa=enviar_wa,
        enviar_mail=enviar_mail,
    )


def _exigir_data_reagendamento(raw):
    """Dia futuro (Brasília) para o status Reagendado."""
    texto = (raw or '').strip()
    if not texto:
        raise ValueError('Informe o dia para reagendar o chamado.')
    try:
        dia = datetime.strptime(texto[:10], '%Y-%m-%d').date()
    except ValueError:
        raise ValueError('Data de reagendamento inválida.')
    if dia <= now_brasilia().date():
        raise ValueError('Escolha um dia futuro para reagendar.')
    return dia


def _reabrir_reagendados_do_dia():
    """No dia marcado, o chamado volta a Pendente e o toque recomeça."""
    hoje = now_brasilia().date()
    rows = (
        Chamado.query.filter(
            Chamado.status == STATUS_REAGENDADO,
            Chamado.data_reagendamento.isnot(None),
            Chamado.data_reagendamento <= hoje,
        )
        .all()
    )
    if not rows:
        return 0
    for chamado in rows:
        chamado.status = STATUS_CAMPANHA_AGUARDANDO
        chamado.atendendo_em = None
    db.session.commit()
    return len(rows)


def _ultima_movimentacao(chamado):
    stamps = [chamado.data_criacao, chamado.encaminhado_em]
    try:
        last_at = (
            db.session.query(func.max(ChamadoAtendimento.data_criacao))
            .filter(ChamadoAtendimento.chamado_id == chamado.id)
            .scalar()
        )
        last_msg = (
            db.session.query(func.max(ChamadoMensagem.data_criacao))
            .filter(ChamadoMensagem.chamado_id == chamado.id)
            .scalar()
        )
        stamps.extend([last_at, last_msg])
    except Exception:
        pass
    stamps = [s for s in stamps if s]
    return max(stamps) if stamps else chamado.data_criacao


def _alertas_sla_e_parada(chamados_abertos):
    """Alertas de SLA próximo/vencido e ticket parado — alimentam o sino."""
    agora = datetime.utcnow()
    items = []
    for c in chamados_abertos:
        info = sla_do_chamado(c)
        url = url_for('main.ver_chamado', id=c.id)
        cliente = c.cliente.nome if c.cliente else '—'
        if info:
            if info.get('atendimento_vencido') or info.get('solucao_vencida'):
                qual = 'solução' if info.get('solucao_vencida') else 'atendimento'
                items.append({
                    'id': c.id,
                    'numero_chamado': c.numero_chamado,
                    'cliente': cliente,
                    'tipo': f'SLA {qual} vencido',
                    'setor_destino': c.mesa.nome if c.mesa else (c.setor_destino or ''),
                    'url_atender': url,
                })
            elif info.get('atendimento_proximo') or info.get('solucao_proxima'):
                qual = 'solução' if info.get('solucao_proxima') else 'atendimento'
                items.append({
                    'id': c.id,
                    'numero_chamado': c.numero_chamado,
                    'cliente': cliente,
                    'tipo': f'SLA {qual} vence em breve',
                    'setor_destino': c.mesa.nome if c.mesa else (c.setor_destino or ''),
                    'url_atender': url,
                })
        if (c.status or '') == STATUS_AGUARDANDO_INTEGRACAO:
            continue
        ult = _ultima_movimentacao(c)
        if ult and (agora - ult) >= timedelta(hours=TICKET_PARADO_HORAS):
            items.append({
                'id': c.id,
                'numero_chamado': c.numero_chamado,
                'cliente': cliente,
                'tipo': f'Sem atualização há {TICKET_PARADO_HORAS}h',
                'setor_destino': c.mesa.nome if c.mesa else (c.setor_destino or ''),
                'url_atender': url,
            })
    return items


def _status_inicial_novo():
    allowed = {
        'Pendente', 'Em Andamento', STATUS_AGUARDAR_PECA, STATUS_ENCAMINHADO,
        STATUS_AGUARDANDO_INTEGRACAO, STATUS_REAGENDADO, STATUS_DEVOLVIDO,
    }
    status = (request.args.get('status') or 'Pendente').strip()
    return status if status in allowed else 'Pendente'


RELATORIOS_CATALOGO = (
    {
        'key': 'atendentes',
        'label': 'Atendentes',
        'icon': 'fa-user-clock',
        'items': [
            {'slug': 'atraso-apontamentos', 'label': 'Atraso de apontamentos'},
            {'slug': 'carga-trabalho', 'label': 'Carga de trabalho'},
            {'slug': 'chat-detalhado', 'label': 'Chat detalhado'},
            {'slug': 'deslocamentos', 'label': 'Deslocamentos'},
            {'slug': 'executivo-atendentes', 'label': 'Executivo de atendentes'},
            {'slug': 'extrato-apontamentos', 'label': 'Extrato de apontamentos'},
            {'slug': 'grafico-apontamentos', 'label': 'Gráfico de apontamentos'},
            {'slug': 'picos-atendimento', 'label': 'Picos de atendimento'},
        ],
    },
    {
        'key': 'faturamento',
        'label': 'Faturamento',
        'icon': 'fa-file-invoice-dollar',
        'items': [
            {'slug': 'erros-faturamento', 'label': 'Erros de faturamento'},
            {'slug': 'extrato-consumo-cliente', 'label': 'Extrato de consumo cliente'},
            {'slug': 'faturamentos-pendentes', 'label': 'Faturamentos pendentes'},
            {'slug': 'grafico-consumo-contrato', 'label': 'Gráfico consumo contrato'},
            {'slug': 'historico-faturamentos', 'label': 'Histórico de faturamentos'},
            {'slug': 'reajuste-contratos', 'label': 'Reajuste de contratos'},
            {'slug': 'valores-extras', 'label': 'Valores extras'},
        ],
    },
    {
        'key': 'administrativo',
        'label': 'Administrativo',
        'icon': 'fa-briefcase',
        'items': [
            {'slug': 'avaliacoes-atendimento', 'label': 'Avaliações de atendimento'},
            {'slug': 'avaliacoes-conhecimentos', 'label': 'Avaliações de conhecimentos'},
            {'slug': 'catalogo-servico', 'label': 'Catálogo de serviço'},
            {'slug': 'eficiencia-atendimento', 'label': 'Eficiência de atendimento'},
            {'slug': 'engajamento-clientes', 'label': 'Engajamento clientes'},
            {'slug': 'executivo', 'label': 'Executivo'},
            {'slug': 'exportar', 'label': 'Exportar'},
            {'slug': 'gestao-indicadores', 'label': 'Gestão e indicadores'},
        ],
    },
    {
        'key': 'recurso',
        'label': 'Recurso',
        'icon': 'fa-headset',
        'items': [
            {'slug': 'gatilhos-disparados', 'label': 'Gatilhos disparados'},
            {'slug': 'historico-acoes', 'label': 'Histórico de ações'},
            {'slug': 'historico-gatilhos', 'label': 'Histórico de gatilhos'},
            {'slug': 'informacoes-recursos', 'label': 'Informações dos recursos'},
            {'slug': 'softwares-licencas', 'label': 'Softwares e licenças'},
        ],
    },
    {
        'key': 'excluidos',
        'label': 'Excluídos e bloqueados',
        'icon': 'fa-ban',
        'items': [
            {'slug': 'contatos-bloqueados', 'label': 'Contatos bloqueados'},
            {'slug': 'pre-tickets-excluidos', 'label': 'Pré-tickets excluídos'},
            {'slug': 'recursos-excluidos', 'label': 'Recursos excluídos'},
            {'slug': 'senhas-excluidas', 'label': 'Senhas excluídas'},
        ],
    },
)

RELATORIOS_LIVE = {
    'gestao-indicadores',
    'carga-trabalho',
    'executivo-atendentes',
    'executivo',
}


def _query_chamados_usuario(user):
    q = Chamado.query.options(
        joinedload(Chamado.cliente),
        joinedload(Chamado.mesa),
        joinedload(Chamado.contrato),
        joinedload(Chamado.atendente),
    )
    if not _ve_todos_tickets(user):
        q = q.filter(_filtro_chamados_usuario(user))
    return q.order_by(Chamado.data_criacao.desc())


def _grupos_tickets(chamados):
    grupos = []
    for key, label, statuses in ESTAGIOS_TICKET:
        grupos.append({
            'key': key,
            'label': label,
            'status_novo': statuses[0],
            'tickets': [c for c in chamados if c.status in statuses],
        })
    fechados = [c for c in chamados if status_fechado(c.status)]
    return grupos, fechados


def _eh_gestor(usuario):
    return bool(usuario and (usuario.is_master or usuario.tipo == 'admin'))


def _ultimo_hop(chamado):
    return (
        ChamadoEncaminhamento.query
        .filter_by(chamado_id=chamado.id)
        .order_by(ChamadoEncaminhamento.id.desc())
        .first()
    )


def _setor_origem_atual(chamado):
    origem = normalizar_setor_chamado(getattr(chamado, 'setor_origem', None))
    if origem:
        return origem
    hop = _ultimo_hop(chamado)
    if hop:
        de = normalizar_setor_chamado(hop.de_setor)
        if de:
            return de
    encaminhado_por = chamado.encaminhado_por
    if encaminhado_por:
        s = _setor_usuario(encaminhado_por)
        if s:
            return s
    if getattr(chamado, 'tecnico_id', None):
        tec = Usuario.query.get(chamado.tecnico_id)
        s = _setor_usuario(tec)
        if s:
            return s
    return ''


def _pode_devolver(chamado, usuario):
    """Técnico do setor destino de um encaminhamento aberto (não de uma devolução)."""
    dest = normalizar_setor_chamado(chamado.setor_destino)
    if not dest or not usuario:
        return False
    user_setor = _setor_usuario(usuario)
    if not (_eh_gestor(usuario) or dest == user_setor):
        return False
    hop = _ultimo_hop(chamado)
    if hop:
        if (hop.tipo or '') == TIPO_HOP_DEVOLVER:
            return False
        para = normalizar_setor_chamado(hop.para_setor)
        return bool(not para or para == dest)
    origem = _setor_origem_atual(chamado)
    if origem and origem != dest:
        return True
    if chamado.encaminhado_por_id and chamado.encaminhado_por_id != usuario.id:
        return True
    return False


def _setor_atuacao(usuario, chamado):
    return _setor_usuario(usuario) or normalizar_setor_chamado(chamado.setor_destino) or ''


def _normalizar_email(email):
    """E-mail normalizado para vínculo técnico ↔ acesso (trim + lower)."""
    return (email or '').strip().lower() or None


def _usuario_por_email(email):
    """Busca Usuario (Acesso) pelo e-mail normalizado."""
    email = _normalizar_email(email)
    if not email:
        return None
    return Usuario.query.filter(func.lower(Usuario.email) == email).first()


def _vincular_tecnicos_ao_usuario(usuario):
    """
    Liga ChamadoTecnico ↔ Usuario pelo e-mail.
    - Todos os técnicos com o mesmo e-mail recebem usuario_id.
    - Técnicos que apontavam para este usuário e mudaram de e-mail são desvinculados.
    """
    if not usuario or not getattr(usuario, 'id', None):
        return
    email = _normalizar_email(usuario.email)
    for t in ChamadoTecnico.query.filter(ChamadoTecnico.usuario_id == usuario.id).all():
        if _normalizar_email(t.email) != email:
            t.usuario_id = None
    if not email:
        return
    for t in ChamadoTecnico.query.filter(func.lower(ChamadoTecnico.email) == email).all():
        t.usuario_id = usuario.id


def _setores_tecnico_usuario(usuario):
    """IDs de chamado_setores onde o usuário está cadastrado como técnico."""
    try:
        return {t.setor_id for t in _registros_tecnico_usuario(usuario) if t.setor_id}
    except Exception:
        return set()


def _mesas_tecnico_usuario(usuario):
    """IDs das mesas de serviço do cadastro de técnico do login."""
    ids = set()
    try:
        for tec in _registros_tecnico_usuario(usuario):
            ids.update(m.id for m in (tec.mesas or []))
    except Exception:
        return set()
    return ids


def _chamado_da_equipe(usuario, chamado):
    """True se o chamado cai na mesa do técnico, inclusive quando o login é admin."""
    if not usuario or not chamado:
        return False
    if _ve_todos_tickets(usuario):
        return True
    mesas = _mesas_tecnico_usuario(usuario)
    if not mesas:
        return True
    mesa_id = getattr(chamado, 'mesa_id', None)
    if not mesa_id:
        return True
    return mesa_id in mesas


def _pendencias_chamados(usuario):
    """Pendências do login: tickets abertos (técnicos), encaminhamentos e aguardando peça."""
    if not usuario:
        return []
    setor = _setor_usuario(usuario)
    gestor = _eh_gestor(usuario)
    tecnico_sistema = _eh_tecnico_do_sistema(usuario)
    meus_setores_tecnicos = _setores_tecnico_usuario(usuario)
    mesas = _mesas_tecnico_usuario(usuario)
    seen = set()
    items = []
    rows = (
        Chamado.query.options(joinedload(Chamado.cliente), joinedload(Chamado.encaminhado_por))
        .filter(~Chamado.status.in_(STATUS_FECHADOS))
        .order_by(Chamado.data_criacao.desc())
        .all()
    )
    ver_todos = _ve_todos_tickets(usuario)
    for chamado in rows:
        atribuido_id = getattr(chamado, 'atribuido_usuario_id', None)
        atribuido_para_mim = bool(atribuido_id) and atribuido_id == usuario.id
        if atribuido_id and not atribuido_para_mim and not ver_todos:
            continue
        if mesas and not ver_todos and chamado.mesa_id not in mesas and not atribuido_para_mim:
            continue
        dest = normalizar_setor_chamado(chamado.setor_destino)
        encaminhado_para_mim = bool(dest) and (dest == setor or (gestor and not mesas))
        aguardar_peca = chamado.status == STATUS_AGUARDAR_PECA and (
            chamado.tecnico_id == usuario.id or dest == setor or (gestor and not mesas)
        )
        ticket_do_meu_setor = bool(
            meus_setores_tecnicos and chamado.setor_tecnico_id in meus_setores_tecnicos
        )
        ticket_aberto = (
            tecnico_sistema
            and chamado.status == 'Pendente'
            and _chamado_da_equipe(usuario, chamado)
        )
        if (
            not encaminhado_para_mim
            and not aguardar_peca
            and not ticket_do_meu_setor
            and not ticket_aberto
            and not atribuido_para_mim
        ):
            continue
        if (chamado.status or '') == STATUS_AGUARDANDO_INTEGRACAO:
            continue
        if chamado.id in seen:
            continue
        seen.add(chamado.id)
        origem = _setor_origem_atual(chamado)
        if chamado.status == STATUS_DEVOLVIDO:
            tipo = f'{origem or "Setor"} devolveu {chamado.numero_chamado}'
        elif atribuido_para_mim:
            tipo = 'Atribuído para você'
        elif encaminhado_para_mim and aguardar_peca:
            tipo = 'Aguardar peça / Encaminhado'
        elif encaminhado_para_mim:
            tipo = 'Encaminhado'
        elif ticket_aberto:
            tipo = 'Ticket aberto'
        elif ticket_do_meu_setor:
            nome_setor = chamado.setor_tecnico.nome if chamado.setor_tecnico else 'Setor'
            tipo = f'Ticket aberto para {nome_setor}'
        else:
            tipo = STATUS_AGUARDAR_PECA
        encaminhado_por = chamado.encaminhado_por
        fotos_tipo = (
            TIPO_FOTO_CONSERTO if chamado.status == STATUS_DEVOLVIDO else TIPO_FOTO_ENCAMINHAMENTO
        )
        items.append({
            'id': chamado.id,
            'numero_chamado': chamado.numero_chamado,
            'cliente': chamado.cliente.nome if chamado.cliente else 'N/A',
            'status': chamado.status,
            'tipo': tipo,
            'setor_destino': dest or '',
            'setor_origem': origem or '',
            'instrucoes': chamado.encaminhamento_instrucoes or '',
            'notas': chamado.atendimento_notas or '',
            'fotos': _fotos_chamado_payload(chamado, fotos_tipo),
            'encaminhado_por': encaminhado_por.nome if encaminhado_por else '',
            'encaminhado_em': (
                chamado.encaminhado_em.strftime('%d/%m/%Y %H:%M') if chamado.encaminhado_em else ''
            ),
            'url_atender': url_for('main.listar_chamados', atender=chamado.id),
        })
    return items


def _tipo_foto_chamado(foto):
    tipo = (getattr(foto, 'tipo', None) or '').strip().lower()
    if tipo == TIPO_FOTO_ENCAMINHAMENTO:
        return TIPO_FOTO_ENCAMINHAMENTO
    return TIPO_FOTO_CONSERTO


def _fotos_chamado_payload(chamado, tipo=None):
    itens = []
    for foto in chamado.fotos.order_by(ChamadoFoto.id.desc()).all():
        foto_tipo = _tipo_foto_chamado(foto)
        if tipo and foto_tipo != tipo:
            continue
        itens.append({
            'id': foto.id,
            'url': url_for('static', filename=foto.caminho),
            'nome': foto.nome_original or Path(foto.caminho).name,
            'tipo': foto_tipo,
        })
    return itens


def _arquivos_request(*nomes):
    arquivos = []
    for nome in nomes:
        arquivos.extend(request.files.getlist(nome))
    return arquivos


def _salvar_fotos_chamado(chamado, atendimento, arquivos, tipo=TIPO_FOTO_CONSERTO):
    _UPLOAD_CHAMADOS.mkdir(parents=True, exist_ok=True)
    tipo = TIPO_FOTO_ENCAMINHAMENTO if tipo == TIPO_FOTO_ENCAMINHAMENTO else TIPO_FOTO_CONSERTO
    for arquivo in arquivos:
        if not arquivo or not getattr(arquivo, 'filename', None):
            continue
        original = secure_filename(arquivo.filename)
        if not original:
            continue
        ext = Path(original).suffix.lower()
        if ext not in _FOTO_EXTS:
            continue
        fname = f'ch_{chamado.id}_{uuid.uuid4().hex[:10]}{ext}'
        dest = _UPLOAD_CHAMADOS / fname
        arquivo.save(str(dest))
        db.session.add(ChamadoFoto(
            chamado_id=chamado.id,
            atendimento_id=atendimento.id if atendimento else None,
            caminho=f'uploads/chamados/{fname}',
            nome_original=original,
            filename=fname[:255],
            tipo=tipo,
        ))


def _equipamento_do_chamado(chamado):
    eq = getattr(chamado, 'equipamento_cadastro', None)
    if eq is not None:
        return eq
    if getattr(chamado, 'equipamento_id', None):
        return Equipamento.query.get(chamado.equipamento_id)
    codigo = (getattr(chamado, 'patrimonio', None) or '').strip()
    if not codigo or not getattr(chamado, 'cliente_id', None):
        return None
    return Equipamento.query.filter_by(patrimonio=codigo, cliente_id=chamado.cliente_id).first()


def _no_estoque(equipamento):
    if bool(getattr(equipamento, 'em_estoque', False)):
        return True
    return (getattr(equipamento, 'setor', None) or '').strip().lower() == 'estoque'


def _opcoes_estoque(cliente_id, exceto_id=None):
    if not cliente_id:
        return []
    q = Equipamento.query.filter(
        Equipamento.cliente_id == cliente_id,
        Equipamento.ativo.is_(True),
        db.or_(
            Equipamento.em_estoque.is_(True),
            Equipamento.setor == 'Estoque',
        ),
    )
    if exceto_id:
        q = q.filter(Equipamento.id != exceto_id)
    itens = q.order_by(Equipamento.patrimonio.asc(), Equipamento.nome_equipamento.asc()).all()
    opcoes = []
    for item in itens:
        opcoes.append({
            'id': item.id,
            'patrimonio': item.patrimonio or '',
            'nome': item.nome_equipamento or '',
            'marca': item.marca or '',
            'modelo': item.modelo or '',
            'setor': item.setor or '',
            'local': item.local or '',
        })
    return opcoes


def _transferir_patrimonio(chamado, novo_id_raw):
    """Tira o patrimônio do chamado do lugar e põe no lugar um equipamento do setor Estoque."""
    raw = (novo_id_raw or '').strip()
    if not raw:
        return None
    try:
        novo_id = int(raw)
    except (TypeError, ValueError):
        raise ValueError('Equipamento do estoque inválido.')
    ruim = _equipamento_do_chamado(chamado)
    if ruim is None:
        raise ValueError('Este chamado não tem patrimônio para substituir.')
    if _no_estoque(ruim):
        raise ValueError('O patrimônio deste chamado já está no estoque.')
    if ruim.id == novo_id:
        raise ValueError('Escolha outro equipamento do estoque.')
    novo = Equipamento.query.get(novo_id)
    if not novo or not novo.ativo:
        raise ValueError('Equipamento do estoque não encontrado.')
    if not _no_estoque(novo):
        raise ValueError('O equipamento escolhido não está no estoque.')
    if novo.cliente_id != ruim.cliente_id:
        raise ValueError('O equipamento do estoque é de outro cliente.')
    novo.setor = ruim.setor
    novo.localizacao = ruim.localizacao
    novo.local = ruim.local
    novo.usuario_equipamento = ruim.usuario_equipamento
    novo.em_estoque = False
    ruim.setor = 'Estoque'
    ruim.localizacao = 'Estoque'
    ruim.local = 'Estoque'
    ruim.usuario_equipamento = None
    ruim.em_estoque = True
    chamado.equipamento_id = novo.id
    chamado.patrimonio = novo.patrimonio
    chamado.equipamento = novo.nome_equipamento
    return ruim, novo


def _chamado_atender_payload(chamado, usuario=None):
    todas = _fotos_chamado_payload(chamado)
    origem = _setor_origem_atual(chamado)
    encaminhado_por = chamado.encaminhado_por
    pode_devolver = _pode_devolver(chamado, usuario) if usuario else False
    eq = _equipamento_do_chamado(chamado)
    pode_transferir = bool(eq and eq.ativo and not _no_estoque(eq))
    return {
        'id': chamado.id,
        'numero_chamado': chamado.numero_chamado,
        'cliente': chamado.cliente.nome if chamado.cliente else 'N/A',
        'status': chamado.status,
        'prioridade': chamado.prioridade,
        'descricao': chamado.descricao or '',
        'atendimento_notas': chamado.atendimento_notas or '',
        'setor_destino': chamado.setor_destino or '',
        'setor_origem': origem or '',
        'encaminhamento_instrucoes': chamado.encaminhamento_instrucoes or '',
        'encaminhado_por': encaminhado_por.nome if encaminhado_por else '',
        'encaminhado_por_setor': _setor_usuario(encaminhado_por) if encaminhado_por else '',
        'encaminhado_em': (
            chamado.encaminhado_em.strftime('%d/%m/%Y %H:%M') if chamado.encaminhado_em else ''
        ),
        'pode_devolver': pode_devolver,
        'setor_devolver': origem if pode_devolver else '',
        'usuario_setor': _setor_usuario(usuario) if usuario else '',
        'fotos': [f for f in todas if f['tipo'] != TIPO_FOTO_ENCAMINHAMENTO],
        'fotos_encaminhamento': [f for f in todas if f['tipo'] == TIPO_FOTO_ENCAMINHAMENTO],
        'setores': listar_setores(TIPO_SETOR_CHAMADOS),
        'atendente_id': getattr(chamado, 'atendente_id', None),
        'atendente_nome': _nome_atendente(chamado),
        'atribuido_usuario_id': getattr(chamado, 'atribuido_usuario_id', None),
        'atribuido_nome': chamado.atribuido.nome if getattr(chamado, 'atribuido', None) else '',
        'atribuido_tecnico_id': (
            _tecnico_id_do_usuario(getattr(chamado, 'atribuido_usuario_id', None))
            if usuario and usuario_pode_atribuir_chamado(usuario) else None
        ),
        'data_inicio_atendimento': fmt_brasilia(getattr(chamado, 'data_inicio_atendimento', None)),
        'data_conclusao': fmt_brasilia(getattr(chamado, 'data_conclusao', None)),
        'data_reagendamento': (
            chamado.data_reagendamento.strftime('%d/%m/%Y') if getattr(chamado, 'data_reagendamento', None) else ''
        ),
        'data_reagendamento_iso': (
            chamado.data_reagendamento.isoformat() if getattr(chamado, 'data_reagendamento', None) else ''
        ),
        'patrimonio': (eq.patrimonio if eq else chamado.patrimonio) or '',
        'equipamento': (eq.nome_equipamento if eq else chamado.equipamento) or '',
        'equipamento_id': eq.id if eq else chamado.equipamento_id,
        'equipamento_setor': (eq.setor or eq.localizacao or '') if eq else '',
        'equipamento_usuario': (eq.usuario_equipamento or '') if eq else '',
        'pode_transferir': pode_transferir,
        'estoque_opcoes': _opcoes_estoque(eq.cliente_id if eq else chamado.cliente_id, eq.id if eq else None) if pode_transferir else [],
    }

@main.route('/instalar-certificado')
@main.route('/https-ajuda')
def instalar_certificado():
    """Ajuda pública para confiar no certificado autoassinado (Windows)."""
    return render_template(
        'instalar_certificado.html',
        is_https=request.is_secure,
        cert_http_url=_http_cert_download_url(),
    )


@main.route('/certificado.cer')
def download_certificado_cer():
    """Serve só o certificado público em DER (.cer). Nunca a chave privada."""
    from generate_certs import load_public_cert_der

    try:
        der = load_public_cert_der()
    except Exception as exc:
        return (
            f'Certificado indisponível. Gere com generate_certs.py ({exc})',
            503,
            {'Content-Type': 'text/plain; charset=utf-8'},
        )
    return Response(
        der,
        mimetype='application/x-x509-ca-cert',
        headers={
            'Content-Disposition': 'attachment; filename="sao-geraldo-local.cer"',
            'Cache-Control': 'no-store',
            'X-Content-Type-Options': 'nosniff',
        },
    )


@main.route('/downloads/instalar-certificado.bat')
def download_instalar_certificado_bat():
    """Instalador Windows: baixa o .cer público e importa no Trusted Root do usuário."""
    body = _build_trust_installer_bat(_http_cert_download_url())
    return Response(
        body,
        mimetype='application/x-bat',
        headers={
            'Content-Disposition': 'attachment; filename="instalar-certificado.bat"',
            'Cache-Control': 'no-store',
            'X-Content-Type-Options': 'nosniff',
        },
    )


@main.route('/downloads/trust_local_cert.ps1')
def download_trust_local_cert_ps1():
    """PowerShell one-liner-friendly: importa .cer ao lado ou baixa via HTTP."""
    cert_url = _http_cert_download_url().replace("'", "''")
    body = f"""# Instala o certificado PUBLICO no Current User \\ Trusted Root.
# Uso: clique direito -> Executar com PowerShell
#  ou: powershell -ExecutionPolicy Bypass -File .\\trust_local_cert.ps1
#
# O navegador NAO instala CA sozinho — este script precisa da sua acao.

$ErrorActionPreference = 'Stop'
$CertUrl = '{cert_url}'
$CertPath = Join-Path $PSScriptRoot 'sao-geraldo-local.cer'
if (-not (Test-Path -LiteralPath $CertPath)) {{
    $CertPath = Join-Path $env:TEMP 'sao-geraldo-local.cer'
    Write-Host "Baixando certificado de $CertUrl ..."
    Invoke-WebRequest -Uri $CertUrl -OutFile $CertPath -UseBasicParsing
}}

$cert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2((Resolve-Path -LiteralPath $CertPath))
$store = New-Object System.Security.Cryptography.X509Certificates.X509Store(
    [System.Security.Cryptography.X509Certificates.StoreName]::Root,
    [System.Security.Cryptography.X509Certificates.StoreLocation]::CurrentUser
)
$store.Open([System.Security.Cryptography.X509Certificates.OpenFlags]::ReadWrite)
try {{
    $existing = $store.Certificates | Where-Object {{ $_.Thumbprint -eq $cert.Thumbprint }}
    if ($existing) {{
        Write-Host "Ja confiavel: $($cert.Thumbprint)"
    }} else {{
        $store.Add($cert)
        Write-Host "Importado em CurrentUser\\Root: $($cert.Thumbprint)"
    }}
}} finally {{
    $store.Close()
}}

Write-Host "Subject: $($cert.Subject)"
Write-Host "Feche e reabra Chrome/Edge, depois abra o site em HTTPS."
"""
    return Response(
        body,
        mimetype='application/octet-stream',
        headers={
            'Content-Disposition': 'attachment; filename="trust_local_cert.ps1"',
            'Cache-Control': 'no-store',
            'X-Content-Type-Options': 'nosniff',
        },
    )


@main.route('/login', methods=['GET', 'POST'])
def login():
    """Página de login"""
    if request.method == 'POST':
        email = request.form['email']
        senha = request.form['senha']
        user = Usuario.query.filter_by(email=email, ativo=True).first()
        if user and check_password_hash(user.senha, senha):
            session['user_id'] = user.id
            session['user_name'] = user.nome
            try:
                from audit_service import registrar_auditoria
                registrar_auditoria(
                    'login',
                    modulo='sistema',
                    entidade='usuario',
                    entidade_id=str(user.id),
                    detalhe={'email': email},
                    usuario_id=user.id,
                    usuario_nome=user.nome,
                    status_http=200,
                    sucesso=True,
                )
            except Exception:
                pass
            session['mostrar_pendencias'] = True
            flash('Login realizado com sucesso!', 'success')
            return redirect(url_for('main.inicio'))
        else:
            try:
                from audit_service import registrar_auditoria
                registrar_auditoria(
                    'login',
                    modulo='sistema',
                    entidade='usuario',
                    detalhe={'email': email, 'resultado': 'falha'},
                    usuario_nome=email,
                    status_http=401,
                    sucesso=False,
                )
            except Exception:
                pass
            flash('Email ou senha incorretos.', 'error')
    return render_template('login.html', show_https_cert_help=request.is_secure)

@main.route('/logout')
def logout():
    """Logout do usuário"""
    try:
        from audit_service import registrar_auditoria
        registrar_auditoria(
            'logout',
            modulo='sistema',
            entidade='usuario',
            entidade_id=str(session.get('user_id') or ''),
            detalhe='Logout',
            sucesso=True,
            status_http=200,
        )
    except Exception:
        pass
    session.clear()
    flash('Você foi deslogado com sucesso.', 'success')
    return redirect(url_for('main.login'))


RESET_VALIDADE_HORAS = 2
MSG_RESET_ENVIADO = (
    'Se o e-mail estiver cadastrado, enviamos um link para redefinir a senha.'
)


def _gerar_link_redefinicao(usuario):
    token = secrets.token_urlsafe(32)
    usuario.reset_token = token
    usuario.reset_token_expira = datetime.utcnow() + timedelta(hours=RESET_VALIDADE_HORAS)
    db.session.commit()
    return url_for('main.redefinir_senha', token=token, _external=True)


def _enviar_link_redefinicao(usuario):
    from email_service import enviar_redefinicao_senha

    link = _gerar_link_redefinicao(usuario)
    enviar_redefinicao_senha(usuario.email, usuario.nome or 'usuário', link)


def _usuario_por_token_reset(token):
    if not token:
        return None
    usuario = Usuario.query.filter_by(reset_token=token, ativo=True).first()
    if not usuario or not usuario.reset_token_expira:
        return None
    if usuario.reset_token_expira < datetime.utcnow():
        return None
    return usuario


@main.route('/esqueci-senha', methods=['GET', 'POST'])
def esqueci_senha():
    if request.method == 'POST':
        from email_service import smtp_configurado

        if not smtp_configurado():
            flash(
                'O envio de e-mail ainda não está configurado no servidor. Fale com a informática.',
                'error',
            )
            return render_template('esqueci_senha.html')
        email = (request.form.get('email') or '').strip().lower()
        usuario = Usuario.query.filter_by(email=email, ativo=True).first() if email else None
        if usuario:
            try:
                _enviar_link_redefinicao(usuario)
            except Exception as exc:
                print(f'Falha ao enviar e-mail de redefinição: {exc}')
                flash(
                    'Não foi possível enviar o e-mail agora. Tente novamente ou fale com a informática.',
                    'error',
                )
                return render_template('esqueci_senha.html')
        flash(MSG_RESET_ENVIADO, 'success')
        return redirect(url_for('main.login'))
    return render_template('esqueci_senha.html')


@main.route('/redefinir-senha/<token>', methods=['GET', 'POST'])
def redefinir_senha(token):
    usuario = _usuario_por_token_reset(token)
    if not usuario:
        flash('Este link de redefinição é inválido ou já expirou. Solicite um novo.', 'error')
        return redirect(url_for('main.esqueci_senha'))

    if request.method == 'POST':
        nova = request.form.get('senha') or ''
        confirma = request.form.get('confirma_senha') or ''
        if len(nova) < 6:
            flash('A nova senha deve ter pelo menos 6 caracteres.', 'error')
            return render_template('redefinir_senha.html', token=token)
        if nova != confirma:
            flash('A confirmação não confere com a nova senha.', 'error')
            return render_template('redefinir_senha.html', token=token)
        usuario.senha = generate_password_hash(nova)
        usuario.reset_token = None
        usuario.reset_token_expira = None
        db.session.commit()
        flash('Senha redefinida. Faça login com a nova senha.', 'success')
        return redirect(url_for('main.login'))

    return render_template('redefinir_senha.html', token=token)


@main.route('/alterar-senha', methods=['GET', 'POST'])
@login_required
def alterar_senha():
    usuario = Usuario.query.get(session['user_id'])
    if not usuario:
        flash('Usuário não encontrado.', 'error')
        return redirect(url_for('main.login'))
    if not usuario.pode_opcao_portal('alterar_senha'):
        flash('Você não tem permissão para alterar senha.', 'error')
        if _wants_json():
            return jsonify({'ok': False, 'message': 'Sem permissão para alterar senha.'}), 403
        return redirect(url_for('main.inicio'))
    if request.method == 'POST':
        acao = request.form.get('acao') or 'alterar'
        if acao == 'enviar_email':
            try:
                _enviar_link_redefinicao(usuario)
                msg = f'Enviamos o link de redefinição para {usuario.email}.'
                if _wants_json():
                    return jsonify({'ok': True, 'message': msg})
                flash(msg, 'success')
            except Exception as exc:
                print(f'Falha ao enviar e-mail de redefinição: {exc}')
                msg = (
                    'Não foi possível enviar o e-mail agora. Confira a configuração SMTP ou tente de novo.'
                )
                if _wants_json():
                    return jsonify({'ok': False, 'message': msg}), 400
                flash(msg, 'error')
            return redirect(url_for('main.alterar_senha'))

        atual = request.form.get('senha_atual') or ''
        nova = request.form.get('senha') or ''
        confirma = request.form.get('confirma_senha') or ''
        erro = None
        if not check_password_hash(usuario.senha, atual):
            erro = 'A senha atual está incorreta.'
        elif len(nova) < 6:
            erro = 'A nova senha deve ter pelo menos 6 caracteres.'
        elif nova != confirma:
            erro = 'A confirmação não confere com a nova senha.'
        if erro:
            if _wants_json():
                return jsonify({'ok': False, 'message': erro}), 400
            flash(erro, 'error')
            return render_template('alterar_senha.html', usuario=usuario)
        usuario.senha = generate_password_hash(nova)
        usuario.reset_token = None
        usuario.reset_token_expira = None
        db.session.commit()
        if _wants_json():
            return jsonify({'ok': True, 'message': 'Senha alterada com sucesso.'})
        flash('Senha alterada com sucesso.', 'success')
        return redirect(url_for('main.inicio'))

    return render_template('alterar_senha.html', usuario=usuario)


def _wants_json():
    accept = request.headers.get('Accept') or ''
    return (
        request.headers.get('X-Requested-With') == 'XMLHttpRequest'
        or 'application/json' in accept
    )


def _backup_info_view():
    try:
        from backup_service import info_backup
        return info_backup()
    except Exception:
        return {
            'email': '',
            'horario': '23:50',
            'mensagem': '',
            'tem_arquivo': False,
            'ultimo_em_fmt': '',
            'ultimo_bytes_fmt': '',
            'ultimo_erro': '',
        }


def _resposta_configuracao(ok, message, code=200, backup=None):
    if backup is None:
        backup = _backup_info_view()
    if _wants_json():
        return jsonify({'ok': ok, 'message': message, 'backup': backup}), code
    flash(message, 'success' if ok else 'error')
    return redirect(url_for('main.configuracoes'))


def _cliente_fixo_acesso(user):
    """Hospital travado de quem entrou com 'Somente nutrição e portal' e um cliente."""
    if not user or getattr(user, 'is_master', False):
        return None
    if not user.escopo_somente_nutricao_portal():
        return None
    if getattr(user, 'cliente_todos', False):
        return None
    cid = getattr(user, 'cliente_id', None)
    return int(cid) if cid else None


def _acesso_fora_do_hospital(ator, acesso):
    fixo = _cliente_fixo_acesso(ator)
    if not fixo or acesso is None:
        return False
    if getattr(acesso, 'cliente_todos', False):
        return True
    return getattr(acesso, 'cliente_id', None) != fixo


def _negar_acesso_de_outro_hospital(ator, acesso):
    if not _acesso_fora_do_hospital(ator, acesso):
        return None
    msg = 'Este acesso não pertence ao hospital vinculado ao seu cadastro.'
    if _wants_json():
        return jsonify({'ok': False, 'message': msg}), 403
    flash(msg, 'error')
    return redirect(url_for('main.inicio'))


def _acesso_payload(usuario):
    cliente_todos = bool(getattr(usuario, 'cliente_todos', False))
    if cliente_todos:
        cliente_nome = 'Todos os clientes'
    elif getattr(usuario, 'cliente', None):
        cliente_nome = usuario.cliente.nome
    else:
        cliente_nome = None
    return {
        'id': usuario.id,
        'nome': usuario.nome,
        'email': usuario.email,
        'ativo': bool(usuario.ativo),
        'is_master': bool(usuario.is_master),
        'setor': _setor_usuario(usuario),
        'setor_nutricao': normalizar_setor(
            TIPO_SETOR_NUTRICAO, getattr(usuario, 'setor_nutricao', None)
        ),
        'cliente_id': getattr(usuario, 'cliente_id', None),
        'cliente_todos': cliente_todos,
        'cliente_nome': cliente_nome,
        'somente_nutricao_portal': bool(getattr(usuario, 'somente_nutricao_portal', False)),
        'sistemas': {chave: usuario.tem_sistema(chave) for chave in SISTEMAS},
        'permissoes': {sistema: permissoes_efetivas(usuario, sistema) for sistema in SISTEMAS},
    }


def _json_text(value):
    """Coerce optional model fields to a JSON-safe string (never Jinja Undefined)."""
    if value is None:
        return ''
    if isinstance(value, str):
        return value
    return str(value)


def _cliente_payload(cliente):
    """Payload JSON para modal de clientes no portal (None em chamados = habilitado)."""
    hab_chamados = getattr(cliente, 'habilitado_chamados', None)
    return {
        'id': int(getattr(cliente, 'id', 0) or 0),
        'nome': _json_text(getattr(cliente, 'nome', None)),
        'endereco': _json_text(getattr(cliente, 'endereco', None)),
        'telefone': _json_text(getattr(cliente, 'telefone', None)),
        'email': _json_text(getattr(cliente, 'email', None)),
        'responsavel': _json_text(getattr(cliente, 'responsavel', None)),
        'telefone_responsavel': _json_text(getattr(cliente, 'telefone_responsavel', None)),
        'habilitado_chamados': hab_chamados is None or bool(hab_chamados),
        'habilitado_nutricao': bool(getattr(cliente, 'habilitado_nutricao', False)),
    }


def _pode_gerenciar_clientes(user):
    return bool(
        user
        and (
            user.pode_opcao_portal('clientes')
            or user.tem_menu('chamados', 'clientes')
            or user.is_master
            or user.tipo == 'admin'
        )
    )


def _rotulo_vinculo_cliente(table_name):
    if str(table_name).startswith('nut_'):
        return 'nutrição'
    return {
        'chamados': 'chamados',
        'equipamentos': 'equipamentos',
        'contratos': 'contratos',
    }.get(table_name, str(table_name).replace('_', ' '))


def _excluir_cliente(cliente):
    """Remove o cliente após desvincular FKs opcionais; bloqueia se houver dados obrigatórios."""
    cid = int(cliente.id)
    ignorar = {'usuarios', 'whatsapp_chamado_usuarios', 'recurso_grupos'}
    vinculos = []
    for table in db.metadata.tables.values():
        if table.name == 'clientes' or table.name in ignorar:
            continue
        for col in table.columns:
            if not any(
                fk.column.table.name == 'clientes' and fk.column.name == 'id'
                for fk in col.foreign_keys
            ):
                continue
            if db.session.execute(table.select().where(col == cid).limit(1)).first():
                vinculos.append(_rotulo_vinculo_cliente(table.name))
    if vinculos:
        nomes = sorted(set(vinculos))
        raise ValueError(
            'Não é possível excluir: há ' + ', '.join(nomes)
            + ' vinculados a este cliente.'
        )

    Usuario.query.filter_by(cliente_id=cid).update(
        {Usuario.cliente_id: None}, synchronize_session=False
    )
    WhatsAppChamadoUsuario.query.filter_by(cliente_id=cid).update(
        {WhatsAppChamadoUsuario.cliente_id: None}, synchronize_session=False
    )
    RecursoGrupo.query.filter_by(cliente_id=cid).delete(synchronize_session=False)
    try:
        from models_logistica import LogisticaEntrega
        LogisticaEntrega.query.filter_by(cliente_id=cid).update(
            {LogisticaEntrega.cliente_id: None}, synchronize_session=False
        )
    except Exception:
        pass

    db.session.delete(cliente)
    db.session.commit()


@main.route('/')
@login_required
def inicio():
    """Tela inicial de escolha entre os sistemas"""
    user = Usuario.query.get(session['user_id'])
    sistemas_liberados = []
    if user:
        for chave, meta in SISTEMAS.items():
            if meta.get('oculto_inicio'):
                continue
            if user.tem_sistema(chave):
                sistemas_liberados.append(chave)

    acessos = []
    acessos_js = []
    acesso_cliente_fixo = _cliente_fixo_acesso(user) if user else None
    clientes_portal = []
    clientes_js = []
    smtp_cfg = {'servidor': '', 'porta': 587, 'usar_tls': True, 'usuario': '', 'remetente': ''}
    senha_salva = False
    smtp_ok = False
    backup_info = _backup_info_view()
    if user and user.pode_opcao_portal('acessos'):
        todos_acessos = Usuario.query.order_by(Usuario.data_criacao.desc()).all()
        if acesso_cliente_fixo:
            todos_acessos = [
                a for a in todos_acessos
                if a.cliente_id == acesso_cliente_fixo and not a.cliente_todos
            ]
        acessos = [a for a in todos_acessos if a.ativo]
        acessos_js = [_acesso_payload(a) for a in todos_acessos]
    if user and user.pode_opcao_portal('clientes'):
        clientes_portal = Cliente.query.order_by(Cliente.data_criacao.desc()).all()
        clientes_js = [_cliente_payload(c) for c in clientes_portal]
    if user and user.pode_opcao_portal('configuracoes'):
        from email_service import obter_config_smtp, smtp_configurado
        raw_cfg = obter_config_smtp()
        smtp_cfg = {k: v for k, v in raw_cfg.items() if k != 'senha'}
        row = ConfiguracaoEmail.query.get(1)
        senha_salva = bool(row and row.senha) or bool(raw_cfg.get('senha'))
        smtp_ok = smtp_configurado()

    pendencias = _pendencias_chamados(user)
    mostrar_pendencias = bool(session.pop('mostrar_pendencias', False) and pendencias)
    clientes_acesso = Cliente.query.order_by(Cliente.nome.asc()).all()
    if acesso_cliente_fixo:
        clientes_acesso = [c for c in clientes_acesso if c.id == acesso_cliente_fixo]
    escopo_nutricao = bool(user and user.escopo_somente_nutricao_portal())
    return render_template(
        'inicio.html',
        user_name=user.nome if user else session.get('user_name', 'Usuário'),
        usuario=user,
        sistemas_liberados=sistemas_liberados,
        acessos=acessos,
        acessos_js=acessos_js,
        sistemas=_sistemas_formulario_acesso(user),
        escopo_nutricao=escopo_nutricao,
        smtp_cfg=smtp_cfg,
        senha_salva=senha_salva,
        smtp_ok=smtp_ok,
        backup_info=backup_info,
        pendencias=pendencias,
        pendencias_js=pendencias,
        mostrar_pendencias=mostrar_pendencias,
        setores_chamados=listar_setores(TIPO_SETOR_CHAMADOS),
        setores_nutricao=listar_setores(TIPO_SETOR_NUTRICAO),
        clientes_acesso=clientes_acesso,
        acesso_cliente_fixo=acesso_cliente_fixo,
        clientes_portal=clientes_portal,
        clientes_js=clientes_js,
    )


@main.route('/acessos')
@login_required
def listar_acessos():
    user = Usuario.query.get(session['user_id'])
    if not user or not user.pode_gerenciar_acessos():
        flash('Você não tem permissão para gerenciar acessos.', 'error')
        return redirect(url_for('main.inicio'))
    visao = (request.args.get('visao') or 'ativos').strip()
    if visao != 'desativados':
        visao = 'ativos'
    query = Usuario.query
    if visao == 'desativados':
        query = query.filter(Usuario.ativo.is_(False))
    else:
        query = query.filter(Usuario.ativo.is_(True))
    fixo = _cliente_fixo_acesso(user)
    if fixo:
        query = query.filter(
            Usuario.cliente_id == fixo,
            db.or_(Usuario.cliente_todos.is_(False), Usuario.cliente_todos.is_(None)),
        )
    acessos = query.order_by(Usuario.data_criacao.desc()).all()
    return render_template(
        'acessos.html',
        acessos=acessos,
        user_name=user.nome,
        visao=visao,
        escopo_nutricao=bool(user.escopo_somente_nutricao_portal()),
    )


def _exigir_gestao_acessos():
    user = Usuario.query.get(session['user_id'])
    if not user or not user.pode_opcao_portal('acessos'):
        flash('Você não tem permissão para gerenciar acessos.', 'error')
        return None
    return user


def _exigir_opcao_portal(menu_key, mensagem=None):
    user = Usuario.query.get(session['user_id'])
    if not user or not user.pode_opcao_portal(menu_key):
        flash(mensagem or 'Você não tem permissão para esta opção.', 'error')
        return None
    return user


@main.route('/configuracoes', methods=['GET', 'POST'])
@login_required
def configuracoes():
    user = _exigir_opcao_portal('configuracoes', 'Você não tem permissão para acessar as configurações.')
    if not user:
        return redirect(url_for('main.inicio'))

    from email_service import obter_config_smtp, smtp_configurado
    from backup_service import HORARIO_PADRAO, email_backup_valido, ensure_backup_schema, normalizar_horario

    try:
        ensure_backup_schema()
    except Exception:
        db.session.rollback()

    if request.method == 'POST':
        servidor = (request.form.get('servidor') or '').strip()
        usuario_smtp = (request.form.get('usuario') or '').strip()
        remetente = (request.form.get('remetente') or '').strip()
        senha_nova = request.form.get('senha') or ''
        try:
            porta = int(request.form.get('porta') or 587)
        except ValueError:
            if _wants_json():
                return jsonify({'ok': False, 'message': 'A porta SMTP precisa ser um número.'}), 400
            flash('A porta SMTP precisa ser um número.', 'error')
            return redirect(url_for('main.configuracoes'))
        if porta < 1 or porta > 65535:
            if _wants_json():
                return jsonify({'ok': False, 'message': 'A porta SMTP é inválida.'}), 400
            flash('A porta SMTP é inválida.', 'error')
            return redirect(url_for('main.configuracoes'))
        if not servidor or not remetente:
            if _wants_json():
                return jsonify({'ok': False, 'message': 'Servidor SMTP e remetente (From) são obrigatórios.'}), 400
            flash('Servidor SMTP e remetente (From) são obrigatórios.', 'error')
            return redirect(url_for('main.configuracoes'))

        email_backup = None
        horario_backup = None
        if 'email_backup' in request.form:
            email_backup = (request.form.get('email_backup') or '').strip().lower()
            if email_backup and not email_backup_valido(email_backup):
                return _resposta_configuracao(False, 'Informe um e-mail válido para receber o backup.', 400)
        if 'backup_horario' in request.form:
            bruto_hora = (request.form.get('backup_horario') or '').strip()
            try:
                horario_backup = normalizar_horario(bruto_hora) if bruto_hora else HORARIO_PADRAO
            except ValueError:
                return _resposta_configuracao(
                    False,
                    'Horário do backup inválido. Use HH:MM, entre 00:00 e 23:59.',
                    400,
                )

        row = ConfiguracaoEmail.query.get(1)
        if not row:
            row = ConfiguracaoEmail(id=1)
            db.session.add(row)
        row.servidor = servidor
        row.porta = porta
        row.usar_tls = request.form.get('usar_tls') == 'on'
        row.usuario = usuario_smtp
        row.remetente = remetente
        if senha_nova:
            row.senha = senha_nova
        if email_backup is not None:
            row.email_backup = email_backup
        if horario_backup is not None:
            row.backup_horario = horario_backup
        db.session.commit()
        cfg_atual = obter_config_smtp()
        backup = _backup_info_view()
        if _wants_json():
            return jsonify({
                'ok': True,
                'message': 'Configurações salvas.',
                'smtp_ok': smtp_configurado(),
                'senha_salva': bool(row.senha) or bool(cfg_atual.get('senha')),
                'backup': backup,
            })
        flash('Configurações salvas.', 'success')
        return redirect(url_for('main.configuracoes'))

    cfg = obter_config_smtp()
    row = ConfiguracaoEmail.query.get(1)
    senha_salva = bool(row and row.senha) or bool(cfg.get('senha'))
    return render_template(
        'configuracoes.html',
        user_name=user.nome,
        cfg=cfg,
        senha_salva=senha_salva,
        smtp_ok=smtp_configurado(),
        backup_info=_backup_info_view(),
    )


@main.route('/configuracoes/backup/enviar', methods=['POST'])
@login_required
def configuracoes_backup_enviar():
    user = _exigir_opcao_portal('configuracoes', 'Você não tem permissão para enviar o backup.')
    if not user:
        if _wants_json():
            return jsonify({'ok': False, 'message': 'Você não tem permissão para enviar o backup.'}), 403
        return redirect(url_for('main.inicio'))
    from backup_service import executar_backup
    resultado = executar_backup(forcar=True)
    return _resposta_configuracao(
        bool(resultado.get('ok')),
        resultado.get('message') or 'Não foi possível enviar o backup.',
        200 if resultado.get('ok') else 400,
        backup=resultado.get('backup'),
    )


@main.route('/configuracoes/backup/restaurar', methods=['POST'])
@login_required
def configuracoes_backup_restaurar():
    user = _exigir_opcao_portal('configuracoes', 'Você não tem permissão para restaurar o backup.')
    if not user:
        if _wants_json():
            return jsonify({'ok': False, 'message': 'Você não tem permissão para restaurar o backup.'}), 403
        return redirect(url_for('main.inicio'))
    from backup_service import restaurar_upload
    try:
        resultado = restaurar_upload(request.files.get('arquivo'), request.form.get('confirmacao'))
    except ValueError as exc:
        return _resposta_configuracao(False, str(exc), 400)
    return _resposta_configuracao(True, resultado.get('message') or 'Banco restaurado.', 200, backup=resultado.get('backup'))


@main.route('/configuracoes/backup/baixar')
@login_required
def configuracoes_backup_baixar():
    user = _exigir_opcao_portal('configuracoes', 'Você não tem permissão para baixar o backup.')
    if not user:
        return redirect(url_for('main.inicio'))
    from backup_service import caminho_backup_atual
    path = caminho_backup_atual()
    if not path:
        flash('Nenhum backup salvo no servidor.', 'error')
        return redirect(url_for('main.configuracoes'))
    return send_file(path, as_attachment=True, download_name=path.name, mimetype='application/octet-stream')


def _sistemas_formulario_acesso(ator):
    """Quem está no escopo de nutrição só concede itens do Sistema Nutrição Hospitalar."""
    if ator and ator.escopo_somente_nutricao_portal():
        return {'nutricao': SISTEMAS['nutricao']}
    return SISTEMAS


def _salvar_acesso_geral(usuario, form, novo=False, ator=None):
    email = _normalizar_email(form.get('email'))
    nome = (form.get('nome') or '').strip()
    senha = form.get('senha') or ''
    if not nome or not email:
        raise ValueError('Nome e e-mail são obrigatórios.')
    outro = Usuario.query.filter(func.lower(Usuario.email) == email, Usuario.id != usuario.id).first()
    if outro:
        raise ValueError('Já existe um acesso com este e-mail.')
    usuario.nome = nome
    usuario.email = email
    ator_escopo = bool(ator and ator.escopo_somente_nutricao_portal())
    if not ator_escopo or 'setor' in form:
        usuario.setor = normalizar_setor_chamado(form.get('setor')) or None
    usuario.setor_nutricao = normalizar_setor(TIPO_SETOR_NUTRICAO, form.get('setor_nutricao')) or None
    usuario.telefone = (form.get('telefone') or '').strip() or None
    cliente_original = usuario.cliente_id
    todos_original = bool(getattr(usuario, 'cliente_todos', False))
    raw_cli = (form.get('cliente_id') or '').strip().lower()
    if raw_cli in ('todos', '__all__'):
        usuario.cliente_id = None
        usuario.cliente_todos = True
    elif raw_cli.isdigit():
        cli = Cliente.query.get(int(raw_cli))
        usuario.cliente_id = cli.id if cli else None
        usuario.cliente_todos = False
    else:
        usuario.cliente_id = None
        usuario.cliente_todos = False
    fixo = _cliente_fixo_acesso(ator)
    if fixo:
        if not novo and (todos_original or cliente_original != fixo):
            raise ValueError('Este acesso não pertence ao hospital vinculado ao seu cadastro.')
        usuario.cliente_id = fixo
        usuario.cliente_todos = False
    if senha:
        usuario.senha = generate_password_hash(senha)
    elif novo:
        raise ValueError('A senha é obrigatória para um novo acesso.')
    if not usuario.is_master:
        usuario.ativo = form.get('ativo') == 'on'
        usuario.tipo = form.get('tipo', 'operador')
        if ator_escopo:
            usuario.somente_nutricao_portal = True
        else:
            usuario.somente_nutricao_portal = form.get('somente_nutricao_portal') == 'on'
    else:
        usuario.somente_nutricao_portal = False
    db.session.add(usuario)
    db.session.flush()
    if usuario.is_master:
        conceder_acesso_total(usuario)
    else:
        if ator_escopo:
            aplicar_permissoes_formulario(usuario, form, apenas=('nutricao',))
        else:
            aplicar_permissoes_formulario(usuario, form)
        if ator_escopo or usuario.escopo_somente_nutricao_portal():
            restringir_a_nutricao_portal(usuario)
    _vincular_tecnicos_ao_usuario(usuario)
    db.session.commit()


def _acesso_e_administrador(acesso):
    return bool(acesso and acesso.is_master)


def _excluir_acesso_geral(acesso, ator):
    """Desativa o acesso. O cadastro permanece para reativação."""
    if _acesso_e_administrador(acesso):
        raise ValueError('Não é possível desativar o administrador.')
    if ator and ator.id == acesso.id:
        raise ValueError('Você não pode desativar o próprio acesso.')
    acesso.ativo = False
    db.session.commit()


def _reativar_acesso_geral(acesso):
    acesso.ativo = True
    db.session.commit()


@main.route('/acessos/setores', methods=['GET', 'POST'])
@login_required
def criar_setor_funcao():
    """Lista (GET) ou cria (POST) função/setor do catálogo de Acessos."""
    user = Usuario.query.get(session['user_id'])
    if not user or not user.pode_gerenciar_acessos():
        if _wants_json():
            return jsonify({'ok': False, 'message': 'Sem permissão para gerenciar acessos.'}), 403
        flash('Você não tem permissão para gerenciar acessos.', 'error')
        return redirect(url_for('main.inicio'))

    if request.method == 'GET':
        tipo = (request.args.get('tipo') or '').strip() or TIPO_SETOR_CHAMADOS
        return jsonify({
            'ok': True,
            'tipo': tipo,
            'setores': listar_setores(tipo),
            'itens': listar_setores_detalhe(tipo),
        })

    data = request.get_json(silent=True) or {}
    tipo = (request.form.get('tipo') or data.get('tipo') or '').strip()
    nome = request.form.get('nome') if request.form.get('nome') is not None else data.get('nome')
    try:
        salvo = adicionar_setor(tipo, nome)
        if _wants_json():
            return jsonify({
                'ok': True,
                'message': 'Função/setor adicionado.',
                'nome': salvo,
                'tipo': tipo,
                'setores': listar_setores(tipo),
                'itens': listar_setores_detalhe(tipo),
            })
        flash('Função/setor adicionado.', 'success')
        return redirect(url_for('main.inicio'))
    except ValueError as e:
        db.session.rollback()
        if _wants_json():
            return jsonify({'ok': False, 'message': str(e)}), 400
        flash(str(e), 'error')
        return redirect(url_for('main.inicio'))
    except IntegrityError:
        db.session.rollback()
        if _wants_json():
            return jsonify({'ok': False, 'message': 'Essa função ou setor já existe.'}), 400
        flash('Essa função ou setor já existe.', 'error')
        return redirect(url_for('main.inicio'))
    except Exception as e:
        db.session.rollback()
        if _wants_json():
            return jsonify({'ok': False, 'message': str(e)}), 400
        flash(str(e), 'error')
        return redirect(url_for('main.inicio'))


@main.route('/acessos/setores/<int:sid>', methods=['PUT', 'DELETE'])
@login_required
def setor_funcao_ops(sid):
    user = Usuario.query.get(session['user_id'])
    if not user or not user.pode_gerenciar_acessos():
        return jsonify({'ok': False, 'message': 'Sem permissão para gerenciar acessos.'}), 403
    try:
        if request.method == 'DELETE':
            tipo = excluir_setor(sid)
            return jsonify({
                'ok': True,
                'message': 'Setor excluído.',
                'tipo': tipo,
                'setores': listar_setores(tipo),
                'itens': listar_setores_detalhe(tipo),
            })
        data = request.get_json(silent=True) or {}
        nome = data.get('nome')
        salvo = atualizar_setor(sid, nome)
        row = SetorFuncao.query.get(sid)
        tipo = row.tipo if row else (data.get('tipo') or TIPO_SETOR_CHAMADOS)
        return jsonify({
            'ok': True,
            'message': 'Setor atualizado.',
            'nome': salvo,
            'tipo': tipo,
            'setores': listar_setores(tipo),
            'itens': listar_setores_detalhe(tipo),
        })
    except ValueError as e:
        db.session.rollback()
        return jsonify({'ok': False, 'message': str(e)}), 400
    except IntegrityError:
        db.session.rollback()
        return jsonify({'ok': False, 'message': 'Essa função ou setor já existe.'}), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({'ok': False, 'message': str(e)}), 400


@main.route('/acessos/novo', methods=['GET', 'POST'])
@login_required
def novo_acesso():
    user = Usuario.query.get(session['user_id'])
    if not user or not user.pode_gerenciar_acessos():
        flash('Você não tem permissão para gerenciar acessos.', 'error')
        return redirect(url_for('main.inicio'))
    if request.method == 'POST':
        try:
            acesso = Usuario(ativo=True, tipo='operador')
            _salvar_acesso_geral(acesso, request.form, novo=True, ator=user)
            if _wants_json():
                return jsonify({
                    'ok': True,
                    'message': 'Acesso cadastrado com sucesso!',
                    'acesso': _acesso_payload(acesso),
                })
            flash('Acesso cadastrado com sucesso!', 'success')
            return redirect(url_for('main.listar_acessos'))
        except Exception as e:
            db.session.rollback()
            if _wants_json():
                return jsonify({'ok': False, 'message': str(e)}), 400
            flash(str(e), 'error')
    return render_template(
        'acesso_form.html',
        acesso=None,
        sistemas=_sistemas_formulario_acesso(user),
        escopo_nutricao=bool(user.escopo_somente_nutricao_portal()),
        permissoes={},
        user_name=user.nome,
        setores_chamados=listar_setores(TIPO_SETOR_CHAMADOS),
        setores_nutricao=listar_setores(TIPO_SETOR_NUTRICAO),
        clientes=Cliente.query.order_by(Cliente.nome.asc()).all(),
        cliente_fixo=_cliente_fixo_acesso(user),
    )


@main.route('/acessos/<int:id>/editar', methods=['GET', 'POST'])
@login_required
def editar_acesso(id):
    user = Usuario.query.get(session['user_id'])
    if not user or not user.pode_gerenciar_acessos():
        flash('Você não tem permissão para gerenciar acessos.', 'error')
        return redirect(url_for('main.inicio'))
    acesso = Usuario.query.get_or_404(id)
    negado = _negar_acesso_de_outro_hospital(user, acesso)
    if negado:
        return negado
    if request.method == 'POST':
        try:
            _salvar_acesso_geral(acesso, request.form, novo=False, ator=user)
            if _wants_json():
                return jsonify({
                    'ok': True,
                    'message': 'Acesso atualizado com sucesso!',
                    'acesso': _acesso_payload(acesso),
                })
            flash('Acesso atualizado com sucesso!', 'success')
            return redirect(url_for('main.listar_acessos'))
        except Exception as e:
            db.session.rollback()
            if _wants_json():
                return jsonify({'ok': False, 'message': str(e)}), 400
            flash(str(e), 'error')
    permissoes = {sistema: permissoes_efetivas(acesso, sistema) for sistema in SISTEMAS}
    return render_template(
        'acesso_form.html',
        acesso=acesso,
        sistemas=_sistemas_formulario_acesso(user),
        escopo_nutricao=bool(user.escopo_somente_nutricao_portal()),
        permissoes=permissoes,
        user_name=user.nome,
        setores_chamados=listar_setores(TIPO_SETOR_CHAMADOS),
        setores_nutricao=listar_setores(TIPO_SETOR_NUTRICAO),
        clientes=Cliente.query.order_by(Cliente.nome.asc()).all(),
        cliente_fixo=_cliente_fixo_acesso(user),
    )


@main.route('/acessos/<int:id>/excluir', methods=['POST', 'DELETE'])
@login_required
def excluir_acesso(id):
    user = Usuario.query.get(session['user_id'])
    if not user or not user.pode_gerenciar_acessos():
        if _wants_json():
            return jsonify({'ok': False, 'message': 'Sem permissão para gerenciar acessos.'}), 403
        flash('Você não tem permissão para gerenciar acessos.', 'error')
        return redirect(url_for('main.inicio'))
    acesso = Usuario.query.get_or_404(id)
    negado = _negar_acesso_de_outro_hospital(user, acesso)
    if negado:
        return negado
    try:
        _excluir_acesso_geral(acesso, user)
        if _wants_json():
            return jsonify({
                'ok': True,
                'message': 'Acesso desativado. Ele sai da lista de ativos e pode ser reativado em Exibir → Desativados.',
                'id': id,
                'acesso': _acesso_payload(acesso),
            })
        flash('Acesso desativado. Ele sai da lista de ativos e pode ser reativado em Exibir → Desativados.', 'success')
        return redirect(url_for('main.listar_acessos'))
    except ValueError as e:
        db.session.rollback()
        if _wants_json():
            return jsonify({'ok': False, 'message': str(e)}), 400
        flash(str(e), 'error')
        return redirect(url_for('main.listar_acessos'))
    except Exception as e:
        db.session.rollback()
        if _wants_json():
            return jsonify({'ok': False, 'message': str(e)}), 400
        flash(str(e), 'error')
        return redirect(url_for('main.listar_acessos'))


@main.route('/acessos/<int:id>/reativar', methods=['POST'])
@login_required
def reativar_acesso(id):
    user = Usuario.query.get(session['user_id'])
    if not user or not user.pode_gerenciar_acessos():
        if _wants_json():
            return jsonify({'ok': False, 'message': 'Sem permissão para gerenciar acessos.'}), 403
        flash('Você não tem permissão para gerenciar acessos.', 'error')
        return redirect(url_for('main.inicio'))
    acesso = Usuario.query.get_or_404(id)
    negado = _negar_acesso_de_outro_hospital(user, acesso)
    if negado:
        return negado
    try:
        _reativar_acesso_geral(acesso)
        if _wants_json():
            return jsonify({
                'ok': True,
                'message': 'Acesso reativado.',
                'id': id,
                'acesso': _acesso_payload(acesso),
            })
        flash('Acesso reativado.', 'success')
        return redirect(url_for('main.listar_acessos', visao='ativos'))
    except Exception as e:
        db.session.rollback()
        if _wants_json():
            return jsonify({'ok': False, 'message': str(e)}), 400
        flash(str(e), 'error')
        return redirect(url_for('main.listar_acessos', visao='desativados'))


def _parse_data_filtro(raw, padrao):
    txt = (raw or '').strip()
    if not txt:
        return padrao
    try:
        return datetime.strptime(txt, '%Y-%m-%d').date()
    except ValueError:
        return padrao


def _barras(pares):
    itens = list(pares)
    topo = max((n for _, n in itens), default=0) or 1
    return [
        {
            'label': label,
            'count': n,
            'pct': max(6, round(n * 100 / topo)) if n else 0,
        }
        for label, n in itens
    ]


def _dia_finalizacao(chamado):
    """Data usada no filtro: conclusão, ou a abertura se o ticket fechou sem ela."""
    bruto = chamado.data_conclusao or chamado.data_criacao
    if not bruto:
        return None
    if isinstance(bruto, datetime):
        return bruto
    return datetime.combine(bruto, datetime.min.time())


def _snapshot_indicador(chamado):
    """Registro leve para os blocos de indicadores do dashboard."""
    equipamento = getattr(chamado, 'equipamento_cadastro', None)
    info = sla_do_chamado(chamado)
    atendente = getattr(chamado, 'atendente', None)
    return {
        'id': chamado.id,
        'numero': chamado.numero_chamado,
        'cliente': chamado.cliente.nome if chamado.cliente else '—',
        'servico': (chamado.tipo_servico or '').strip() or '—',
        'preventiva': _chamado_e_preventiva(chamado),
        'mesa_id': chamado.mesa_id,
        'unidade': normalizar_tipo_eq(equipamento.tipo_equipamento) if equipamento is not None else '',
        'tipo': (equipamento.tipo_recurso or '').strip() if equipamento is not None else '',
        'status': chamado.status or '',
        'fechado': status_fechado(chamado.status),
        'criacao': chamado.data_criacao,
        'inicio': getattr(chamado, 'data_inicio_atendimento', None),
        'conclusao': chamado.data_conclusao,
        'mantenedor': atendente.nome if atendente else 'Sem mantenedor',
        'venc_solucao': info['venc_solucao'] if info else None,
        'prazo_horas': prazo_execucao_do_chamado(chamado),
    }


def _chamados_indicadores_dashboard(args, mesa_filtro):
    """Chamados do período para os gráficos, fora da fila pessoal.

    Execução e atendimentos por mantenedor contam o técnico que atendeu,
    mesmo quando o chamado foi atribuído a outra pessoa.
    """
    hoje = now_brasilia().date()
    inicio = _parse_data_filtro(args.get('ind_de'), hoje - timedelta(days=29))
    fim = _parse_data_filtro(args.get('ind_ate'), hoje)
    if inicio > fim:
        inicio, fim = fim, inicio
    ini_dt = datetime.combine(inicio, datetime.min.time())
    fim_dt = datetime.combine(fim + timedelta(days=1), datetime.min.time())
    q = (
        Chamado.query.options(
            joinedload(Chamado.cliente),
            joinedload(Chamado.atendente),
            joinedload(Chamado.equipamento_cadastro),
            joinedload(Chamado.contrato),
        )
        .filter(Chamado.data_criacao >= ini_dt, Chamado.data_criacao < fim_dt)
    )
    if not mesa_filtro:
        mesa_filtro = args.get('ind_mesa', type=int) or args.get('mesa', type=int)
    if mesa_filtro:
        q = q.filter(Chamado.mesa_id == mesa_filtro)
    return q.all()


def _indicadores_dashboard(chamados, args):
    hoje = now_brasilia().date()
    inicio = _parse_data_filtro(args.get('ind_de'), hoje - timedelta(days=29))
    fim = _parse_data_filtro(args.get('ind_ate'), hoje)
    dados = calcular_indicadores(
        [_snapshot_indicador(chamado) for chamado in chamados],
        inicio,
        fim,
        servico=args.get('ind_servico') or '',
        tipo=args.get('ind_tipo') or '',
        mesa=args.get('ind_mesa') or '',
    )
    for bloco in ('ranking_unidades', 'ranking_servicos', 'tempos', 'execucao'):
        for linha in dados[bloco]:
            for detalhe in linha.get('detalhe') or []:
                detalhe['url'] = url_for('main.ver_chamado', id=detalhe['id'])
    return dados


def _texto_arg(args, *chaves):
    for chave in chaves:
        bruto = args.get(chave)
        if bruto is None:
            continue
        texto = str(bruto).strip()
        if texto:
            return texto
    return ''


class _ArgsDashboard(dict):
    """request.args com .get(type=) para os filtros compartilhados do dashboard."""

    def get(self, key, default=None, type=None):
        val = dict.get(self, key, default)
        if type is not None and val not in (None, ''):
            try:
                return type(val)
            except (TypeError, ValueError):
                return default
        return val


def _filtro_dashboard_args(args):
    """Um período, uma mesa, serviço e tipo para todos os gráficos."""
    hoje = now_brasilia().date()
    chaves = (
        'mesa', 'de', 'ate', 'tecnico',
        'ind_de', 'ind_ate', 'ind_servico', 'ind_tipo', 'ind_mesa',
    )
    data = {}
    for chave in chaves:
        valor = args.get(chave)
        if valor not in (None, ''):
            data[chave] = valor
    if not data.get('ind_de') and data.get('de'):
        data['ind_de'] = data['de']
    if not data.get('ind_ate') and data.get('ate'):
        data['ind_ate'] = data['ate']
    if not data.get('ind_de'):
        data['ind_de'] = (hoje - timedelta(days=29)).isoformat()
    if not data.get('ind_ate'):
        data['ind_ate'] = hoje.isoformat()
    if not data.get('ind_mesa') and data.get('mesa'):
        data['ind_mesa'] = str(data['mesa'])
    return _ArgsDashboard(data)


def _grafico_finalizados_dashboard(args, mesa_filtro):
    """Finalizados no período, agrupados por dia/semana/mês e por técnico."""
    hoje = now_brasilia().date()
    de_txt = _texto_arg(args, 'ind_de', 'de')
    ate_txt = _texto_arg(args, 'ind_ate', 'ate')
    informou_de = bool(de_txt or ate_txt)
    inicio = _parse_data_filtro(de_txt, hoje - timedelta(days=29))
    fim = _parse_data_filtro(ate_txt, hoje)
    if not informou_de:
        qmin = db.session.query(func.min(Chamado.data_conclusao)).filter(
            Chamado.status.in_(STATUS_FECHADOS),
        )
        if mesa_filtro:
            qmin = qmin.filter(Chamado.mesa_id == mesa_filtro)
        primeira = qmin.scalar()
        if primeira:
            dia_primeira = primeira.date() if isinstance(primeira, datetime) else primeira
            if dia_primeira < inicio:
                inicio = dia_primeira
    if inicio > fim:
        inicio, fim = fim, inicio
    tecnico_id = args.get('tecnico', type=int)
    if not mesa_filtro:
        mesa_filtro = args.get('ind_mesa', type=int) or args.get('mesa', type=int)
    servico = _texto_arg(args, 'ind_servico')
    tipo = _texto_arg(args, 'ind_tipo')
    q = (
        Chamado.query.options(
            joinedload(Chamado.atendente),
            joinedload(Chamado.mesa),
            joinedload(Chamado.cliente),
            joinedload(Chamado.equipamento_cadastro),
        )
        .filter(Chamado.status.in_(STATUS_FECHADOS))
    )
    if mesa_filtro:
        q = q.filter(Chamado.mesa_id == mesa_filtro)
    ini_dt = datetime.combine(inicio, datetime.min.time())
    fim_dt = datetime.combine(fim + timedelta(days=1), datetime.min.time())
    rows = []
    for chamado in q.all():
        conclusao = _dia_finalizacao(chamado)
        if conclusao and ini_dt <= conclusao < fim_dt:
            rows.append((chamado, conclusao))
    dias = (fim - inicio).days + 1
    if dias <= 31:
        passo = timedelta(days=1)
        def rotulo(dt):
            return dt.strftime('%d/%m')
        def chave(dt):
            return dt.date()
        cursor = inicio
        buckets = []
        while cursor <= fim:
            buckets.append(cursor)
            cursor += passo
    elif dias <= 120:
        def rotulo(dt):
            ini_sem = dt - timedelta(days=dt.weekday())
            return ini_sem.strftime('%d/%m')
        def chave(dt):
            return dt.date() - timedelta(days=dt.weekday())
        cursor = inicio - timedelta(days=inicio.weekday())
        buckets = []
        while cursor <= fim:
            buckets.append(cursor)
            cursor += timedelta(days=7)
    else:
        def rotulo(dt):
            return dt.strftime('%m/%Y')
        def chave(dt):
            return dt.date().replace(day=1)
        cursor = inicio.replace(day=1)
        buckets = []
        while cursor <= fim:
            buckets.append(cursor)
            if cursor.month == 12:
                cursor = cursor.replace(year=cursor.year + 1, month=1)
            else:
                cursor = cursor.replace(month=cursor.month + 1)
    if dias <= 31:
        def titulo_bucket(dt):
            return dt.strftime('%d/%m/%Y')
    elif dias <= 120:
        def titulo_bucket(dt):
            fim_sem = dt + timedelta(days=6)
            return f'{dt.strftime("%d/%m/%Y")} a {fim_sem.strftime("%d/%m/%Y")}'
    else:
        def titulo_bucket(dt):
            return dt.strftime('%m/%Y')

    def _resumo_finalizado(chamado, conclusao, nome):
        descricao = re.sub(r'\s+', ' ', (chamado.descricao or '').strip())
        if len(descricao) > 120:
            descricao = descricao[:117] + '...'
        return {
            'id': chamado.id,
            'numero': chamado.numero_chamado,
            'quando': conclusao.strftime('%d/%m/%Y %H:%M'),
            'tecnico': nome,
            'mesa': chamado.mesa.nome if chamado.mesa else 'Sem mesa',
            'cliente': chamado.cliente.nome if chamado.cliente else '—',
            'servico': (chamado.tipo_servico or '').strip() or '—',
            'descricao': descricao,
            '_ordem': conclusao,
        }

    def _publicar(itens):
        ordenados = sorted(itens, key=lambda item: item['_ordem'], reverse=True)
        return [{k: v for k, v in item.items() if k != '_ordem'} for item in ordenados]

    por_periodo = Counter()
    por_tecnico = Counter()
    itens_periodo = {}
    itens_tecnico = {}
    lista = []
    for chamado, conclusao in rows:
        if tecnico_id and chamado.atendente_id != tecnico_id:
            continue
        if servico and (chamado.tipo_servico or '').strip() != servico:
            continue
        if tipo:
            equipamento = chamado.equipamento_cadastro
            tipo_item = (equipamento.tipo_recurso or '').strip() if equipamento is not None else ''
            if tipo_item != tipo:
                continue
        nome = chamado.atendente.nome if chamado.atendente else 'Sem técnico'
        resumo = _resumo_finalizado(chamado, conclusao, nome)
        por_periodo[chave(conclusao)] += 1
        por_tecnico[nome] += 1
        itens_periodo.setdefault(chave(conclusao), []).append(resumo)
        itens_tecnico.setdefault(nome, []).append(resumo)
        lista.append(resumo)
    lista = _publicar(lista)
    serie_tecnico = por_tecnico
    total = len(lista)
    periodo = _barras((rotulo(b), por_periodo.get(b, 0)) for b in buckets)
    for barra, bucket in zip(periodo, buckets):
        barra['titulo'] = titulo_bucket(bucket)
        barra['itens'] = _publicar(itens_periodo.get(bucket, []))
    tecnicos_serie = _barras(serie_tecnico.most_common(12))
    for barra in tecnicos_serie:
        barra['titulo'] = barra['label']
        barra['itens'] = _publicar(itens_tecnico.get(barra['label'], []))
    opcoes = []
    vistos = set()
    for tec in ChamadoTecnico.query.filter_by(ativo=True).order_by(ChamadoTecnico.nome.asc()).all():
        if not tec.usuario_id or tec.usuario_id in vistos:
            continue
        vistos.add(tec.usuario_id)
        opcoes.append({'id': tec.usuario_id, 'nome': tec.nome})
    return {
        'de': inicio.strftime('%Y-%m-%d'),
        'ate': fim.strftime('%Y-%m-%d'),
        'tecnico_id': tecnico_id,
        'total': total,
        'periodo': periodo,
        'tecnicos': tecnicos_serie,
        'lista': lista[:80],
    }, opcoes


def _preservar_dashboard(excluir):
    chaves = (
        'mesa', 'de', 'ate', 'tecnico',
        'ind_de', 'ind_ate', 'ind_servico', 'ind_tipo', 'ind_mesa',
        'av_de', 'av_ate', 'av_tecnico', 'av_unidade', 'dia',
    )
    fora = set(excluir or ())
    return {
        chave: request.args.get(chave)
        for chave in chaves
        if request.args.get(chave) and chave not in fora
    }


def _parse_dia_painel(raw):
    hoje = now_brasilia().date()
    return _parse_data_filtro(raw, hoje)


def _filtros_avaliacao(args):
    hoje = now_brasilia().date()
    inicio = _parse_data_filtro(args.get('av_de'), hoje - timedelta(days=29))
    fim = _parse_data_filtro(args.get('av_ate'), hoje)
    if inicio > fim:
        inicio, fim = fim, inicio
    tecnico = args.get('av_tecnico', type=int)
    unidade = args.get('av_unidade', type=int)
    return inicio, fim, tecnico, unidade


@main.route('/dashboard')
@login_required
def dashboard():
    """Dashboard do sistema de gestão de chamados (widgets com dados reais)."""
    _reabrir_reagendados_do_dia()
    user = Usuario.query.get(session['user_id'])
    visiveis = (
        _query_chamados_usuario(user)
        .options(joinedload(Chamado.equipamento_cadastro))
        .all()
    )
    mesas = mesas_ativas()
    filtro_args = _filtro_dashboard_args(request.args)
    mesa_filtro = filtro_args.get('ind_mesa', type=int)
    if mesa_filtro:
        visiveis = [c for c in visiveis if c.mesa_id == mesa_filtro]
    abertos = [c for c in visiveis if not status_fechado(c.status)]
    ids = [c.id for c in visiveis]
    notificacoes = _pendencias_chamados(user)
    alertas = _alertas_sla_e_parada(abertos)
    seen_n = {(n.get('id'), n.get('tipo')) for n in notificacoes}
    for a in alertas:
        key = (a.get('id'), a.get('tipo'))
        if key not in seen_n:
            notificacoes.append(a)
            seen_n.add(key)
    ultimas_respostas = []
    if ids:
        at_rows = (
            ChamadoAtendimento.query.options(joinedload(ChamadoAtendimento.usuario))
            .filter(ChamadoAtendimento.chamado_id.in_(ids))
            .order_by(ChamadoAtendimento.data_criacao.desc())
            .limit(10)
            .all()
        )
        num_by_id = {c.id: c.numero_chamado for c in visiveis}
        for a in at_rows:
            ultimas_respostas.append({
                'chamado_id': a.chamado_id,
                'numero': num_by_id.get(a.chamado_id, ''),
                'texto': (a.o_que_foi_consertado or a.instrucoes or a.status or 'Atualização')[:140],
                'autor': a.usuario.nome if a.usuario else '',
                'quando': a.data_criacao.strftime('%d/%m %H:%M') if a.data_criacao else '',
                'url': url_for('main.listar_chamados', atender=a.chamado_id),
            })
    tickets_index = [{'id': c.id, 'numero': c.numero_chamado} for c in visiveis]
    graf, tecnicos_graf = _grafico_finalizados_dashboard(filtro_args, mesa_filtro)
    dia_painel = _parse_dia_painel(request.args.get('dia'))
    from chamados_avaliacao import montar_atendimento_dia, montar_calendario, relatorio_avaliacoes
    av_de, av_ate, av_tec, av_uni = _filtros_avaliacao(request.args)
    ids_visiveis = [c.id for c in visiveis]
    unidades_av = []
    vistos_un = set()
    for c in visiveis:
        if c.cliente_id and c.cliente and c.cliente_id not in vistos_un:
            vistos_un.add(c.cliente_id)
            unidades_av.append({'id': c.cliente_id, 'nome': c.cliente.nome})
    unidades_av.sort(key=lambda item: (item['nome'] or '').lower())
    atendimento = montar_atendimento_dia(visiveis, dia_painel)
    calendario = montar_calendario(dia_painel, visiveis)
    qs_dia = _preservar_dashboard(('dia',))
    qs_av = _preservar_dashboard(('av_de', 'av_ate', 'av_tecnico', 'av_unidade'))

    def _href_dia(dia_iso):
        return url_for('main.dashboard', dia=dia_iso, **qs_dia) + '#atendimento'

    atendimento['href_anterior'] = _href_dia(atendimento['anterior'])
    atendimento['href_seguinte'] = _href_dia(atendimento['seguinte'])
    atendimento['href_hoje'] = _href_dia(calendario['hoje'])
    calendario['href_anterior'] = _href_dia(calendario['anterior'])
    calendario['href_seguinte'] = _href_dia(calendario['seguinte'])
    for semana in calendario['semanas']:
        for cell in semana:
            cell['href'] = _href_dia(cell['iso'])
    avaliacoes = relatorio_avaliacoes(ids_visiveis, av_de, av_ate, av_tec, av_uni)
    dash = {
        'setores_chat': listar_setores(TIPO_SETOR_CHAMADOS),
    }
    return render_template(
        'dashboard.html',
        dash=dash,
        user_name=user.nome,
        primeiro_nome=_primeiro_nome(user),
        notificacoes=notificacoes,
        ultimas_respostas=ultimas_respostas,
        tickets_index=tickets_index,
        user_setor=_setor_usuario(user),
        mesas=mesas,
        mesa_filtro=mesa_filtro,
        graf=graf,
        tecnicos_graf=tecnicos_graf,
        indicadores=_indicadores_dashboard(
            _chamados_indicadores_dashboard(filtro_args, mesa_filtro),
            filtro_args,
        ),
        atendimento=atendimento,
        calendario=calendario,
        avaliacoes=avaliacoes,
        unidades_av=unidades_av,
        dia_painel=dia_painel.isoformat(),
        qs_dia=qs_dia,
        qs_av=qs_av,
    )


@main.route('/avaliar/<token>', methods=['GET', 'POST'])
def avaliar_atendimento(token):
    """Página pública em que quem abriu o chamado dá a nota."""
    from chamados_avaliacao import NOTAS_AVALIACAO, registrar_por_token
    row = ChamadoAvaliacao.query.filter_by(token=token).first()
    if not row:
        return render_template('avaliar_chamado.html', invalido=True), 404
    mensagem = None
    if request.method == 'POST' and not row.nota:
        _row, mensagem = registrar_por_token(token, request.form.get('nota'))
        row = _row or row
    chamado = Chamado.query.get(row.chamado_id) if row else None
    return render_template(
        'avaliar_chamado.html',
        invalido=False,
        avaliacao=row,
        chamado=chamado,
        notas=NOTAS_AVALIACAO,
        mensagem=mensagem,
    )


@main.route('/chamados')
@login_required
def listar_chamados():
    """Lista chamados visíveis ao usuário (técnicos veem todos os abertos)."""
    _reabrir_reagendados_do_dia()
    user = Usuario.query.get(session['user_id'])
    user_id = session['user_id']
    setor = _setor_usuario(user)
    chamados = _query_chamados_usuario(user).all()
    clientes = _clientes_para_chamados()
    grupos, fechados = _grupos_tickets(chamados)
    if _eh_tecnico_do_sistema(user):
        subtitulo = 'Tickets abertos do sistema e os que você abriu'
    elif setor:
        subtitulo = f'Chamados que você abriu e encaminhamentos para {setor}'
    else:
        subtitulo = 'Chamados que você abriu — todos os status'
    estoque_itens = [
        i.to_dict()
        for i in ChamadoEstoque.query.order_by(ChamadoEstoque.produto.asc()).all()
    ]
    pode_atribuir = usuario_pode_atribuir_chamado(user)
    return render_template(
        'chamados.html',
        chamados=chamados,
        grupos=grupos,
        fechados=fechados,
        clientes=clientes,
        setores=listar_setores(TIPO_SETOR_CHAMADOS),
        subtitulo=subtitulo,
        atender_id=request.args.get('atender', type=int),
        user_setor=setor,
        eu_id=user.id if user else 0,
        eh_gestor=_gestor_de_chamados(user),
        primeiro_nome=_primeiro_nome(user),
        tickets_index=[{'id': c.id, 'numero': c.numero_chamado} for c in chamados],
        mesas=mesas_ativas(),
        estoque_itens=estoque_itens,
        encaminhar_tecnico=pode_atribuir,
        tecnicos_destino=_tecnicos_para_atribuir() if pode_atribuir else [],
    )


@main.route('/chamados/<int:id>')
@login_required
def ver_chamado(id):
    """Ficha do ticket (layout 3 colunas)."""
    user = Usuario.query.get(session['user_id'])
    chamado = Chamado.query.options(
        joinedload(Chamado.cliente),
        joinedload(Chamado.encaminhado_por),
        joinedload(Chamado.mesa),
        joinedload(Chamado.contrato),
    ).get_or_404(id)
    visivel = Chamado.query.filter(_filtro_chamados_usuario(user), Chamado.id == id).first()
    if not visivel and not _eh_gestor(user) and not _ve_todos_tickets(user):
        flash('Você não tem acesso a este ticket.', 'error')
        return redirect(url_for('main.listar_chamados'))
    solicitante = Usuario.query.get(chamado.tecnico_id)
    hops = (
        ChamadoEncaminhamento.query.options(joinedload(ChamadoEncaminhamento.usuario))
        .filter_by(chamado_id=chamado.id)
        .order_by(ChamadoEncaminhamento.id.asc())
        .all()
    )
    atends = (
        ChamadoAtendimento.query.options(joinedload(ChamadoAtendimento.usuario))
        .filter_by(chamado_id=chamado.id)
        .order_by(ChamadoAtendimento.id.asc())
        .all()
    )
    fotos = chamado.fotos.order_by(ChamadoFoto.id.desc()).all()
    ultimos = (
        Chamado.query.filter(Chamado.cliente_id == chamado.cliente_id, Chamado.id != chamado.id)
        .order_by(Chamado.data_criacao.desc())
        .limit(5)
        .all()
    )
    historico = []
    historico.append({
        'quando': chamado.data_criacao,
        'titulo': 'Ticket aberto',
        'texto': f'{solicitante.nome if solicitante else "Usuário"} criou {chamado.numero_chamado}',
    })
    for a in atends:
        historico.append({
            'quando': a.data_criacao,
            'titulo': a.status or 'Atendimento',
            'texto': a.o_que_foi_consertado or a.instrucoes or '',
            'autor': a.usuario.nome if a.usuario else '',
        })
    for h in hops:
        historico.append({
            'quando': h.data_criacao,
            'titulo': (h.tipo or 'encaminhar').title(),
            'texto': f'{(h.de_setor or "—")} → {(h.para_setor or "—")}. {h.instrucoes or h.notas or ""}'.strip(),
            'autor': h.usuario.nome if h.usuario else '',
        })
    historico.sort(key=lambda x: x['quando'] or datetime.min)
    estagio_key, estagio_label = _estagio_do_status(chamado.status)
    mensagens = (
        ChamadoMensagem.query.options(joinedload(ChamadoMensagem.usuario))
        .filter_by(chamado_id=chamado.id)
        .order_by(ChamadoMensagem.data_criacao.asc(), ChamadoMensagem.id.asc())
        .all()
    )
    for m in mensagens:
        historico.append({
            'quando': m.data_criacao,
            'titulo': m.canal or 'Comunicação',
            'texto': m.texto,
            'autor': m.usuario.nome if m.usuario else '',
        })
    historico.sort(key=lambda x: x['quando'] or datetime.min)
    sla = sla_do_chamado(chamado)
    from email_service import smtp_configurado
    from chamados_avaliacao import avaliacao_do_chamado
    return render_template(
        'chamado_detalhe.html',
        chamado=chamado,
        solicitante=solicitante,
        hops=hops,
        atends=atends,
        fotos=fotos,
        ultimos=ultimos,
        historico=historico,
        estagio_label=estagio_label,
        titulo_ticket=_titulo_chamado(chamado),
        aberto=not status_fechado(chamado.status),
        user_setor=_setor_usuario(user),
        setores=listar_setores(TIPO_SETOR_CHAMADOS),
        atender_id=None,
        mensagens=mensagens,
        sla=sla,
        mesas=mesas_ativas(),
        canais=CANAIS_MENSAGEM,
        smtp_ok=smtp_configurado(),
        tab=request.args.get('tab') or '',
        avaliacao=avaliacao_do_chamado(chamado.id),
    )

@main.route('/novo_chamado', methods=['GET', 'POST'])
@login_required
def novo_chamado():
    """Criar novo chamado"""
    clientes = _clientes_para_chamados()
    mesas = mesas_ativas()
    if request.method == 'POST':
        try:
            user = Usuario.query.get(session['user_id'])
            raw_cliente = (request.form.get('cliente_id') or '').strip()
            if raw_cliente.isdigit():
                cliente_id = int(raw_cliente)
            else:
                cli = Cliente.query.filter_by(nome=raw_cliente).first()
                cliente_id = cli.id if cli else None
            if not cliente_id:
                raise ValueError('Selecione um cliente válido.')

            numero_chamado = gerar_numero_chamado()
            setor_tecnico_id_raw = (request.form.get('setor_tecnico_id') or '').strip()
            setor_tecnico_id = int(setor_tecnico_id_raw) if setor_tecnico_id_raw.isdigit() else None
            chamado = Chamado(
                numero_chamado=numero_chamado,
                cliente_id=cliente_id,
                tipo_servico='Manutenção corretiva',
                descricao=request.form['descricao'],
                status=request.form.get('status') or 'Pendente',
                prioridade=normalizar_prioridade(request.form.get('prioridade') or 'Normal'),
                observacoes=request.form.get('observacoes'),
                tecnico_id=session['user_id'],
                mesa_id=resolver_mesa_id(request.form.get('mesa_id')),
                setor_tecnico_id=setor_tecnico_id,
                data_criacao=now_brasilia(),
                canal_abertura='E-mail',
                contato_abertura=(getattr(user, 'email', None) or '').strip() or None,
            )
            vig = contrato_vigente(cliente_id)
            if vig:
                chamado.contrato_id = vig.id
            _vincular_equipamento_chamado(chamado, request.form, cliente_id)

            db.session.add(chamado)
            db.session.flush()
            aplicar_automacoes(chamado, 'criar', user)
            db.session.commit()
            _avisar_abertura_ticket(chamado, user)
            _avisar_abertura_whatsapp(chamado)

            if _wants_json():
                return jsonify({
                    'ok': True,
                    'success': True,
                    'message': 'Chamado criado com sucesso!',
                    'chamado': chamado.to_dict(),
                })

            flash('Chamado criado com sucesso!', 'success')
            return redirect(url_for('main.listar_chamados'))

        except Exception as e:
            db.session.rollback()
            if _wants_json():
                return jsonify({
                    'ok': False,
                    'success': False,
                    'message': f'Erro ao criar chamado: {str(e)}',
                }), 400
            flash(f'Erro ao criar chamado: {str(e)}', 'error')

    setores_tecnicos = ChamadoSetor.query.filter_by(ativo=True).order_by(ChamadoSetor.nome).all()
    return render_template(
        'novo_chamado.html',
        clientes=clientes,
        status_inicial=_status_inicial_novo(),
        mesas=mesas,
        mesa_padrao_id=(mesa_padrao().id if mesa_padrao() else None),
        setores_tecnicos=setores_tecnicos,
    )

@main.route('/chamados/<int:id>/editar', methods=['GET', 'POST'])
@login_required
def editar_chamado(id):
    """Editar chamado existente"""
    chamado = Chamado.query.get_or_404(id)
    clientes = _clientes_para_chamados()

    if request.method == 'POST':
        try:
            status_antes = chamado.status
            data_antes = chamado.data_reagendamento
            chamado.cliente_id = int(request.form['cliente_id'])
            _vincular_equipamento_chamado(chamado, request.form, chamado.cliente_id)
            chamado.tipo_servico = request.form['tipo_servico']
            chamado.descricao = request.form['descricao']
            chamado.status = request.form['status']
            chamado.prioridade = normalizar_prioridade(request.form['prioridade'])
            chamado.observacoes = request.form['observacoes']
            mesa_id = resolver_mesa_id(request.form.get('mesa_id'))
            if mesa_id:
                chamado.mesa_id = mesa_id

            reagendou = False
            if chamado.status == STATUS_REAGENDADO:
                dia_reag = _exigir_data_reagendamento(request.form.get('data_reagendamento'))
                reagendou = status_antes != STATUS_REAGENDADO or data_antes != dia_reag
                chamado.data_reagendamento = dia_reag
                chamado.atendendo_em = None
            elif chamado.status in STATUS_SILENCIA_TOQUE:
                chamado.atendendo_em = None

            if status_fechado(request.form['status']):
                _marcar_conclusao(chamado)

            user = Usuario.query.get(session['user_id'])
            raw_tec = (request.form.get('tecnico_id') or '').strip()
            if raw_tec:
                if not usuario_pode_atribuir_chamado(user):
                    raise ValueError(
                        'Você não tem permissão para vincular o chamado a outro técnico.'
                    )
                tec = _tecnico_cadastrado_com_acesso(
                    raw_tec, 'Selecione o técnico do encaminhamento.',
                )
                chamado.atribuido_usuario_id = tec.usuario_id
                chamado.atendente_id = tec.usuario_id
            elif getattr(chamado, 'atribuido_usuario_id', None):
                chamado.atendente_id = chamado.atribuido_usuario_id
            aviso_usuario = user
            if getattr(chamado, 'atribuido_usuario_id', None):
                aviso_usuario = Usuario.query.get(chamado.atribuido_usuario_id) or user
            aplicar_automacoes(chamado, 'status', user, status_anterior=status_antes)
            if status_fechado(chamado.status) and not status_fechado(status_antes):
                registrar_conhecimento_finalizacao(
                    chamado,
                    aviso_usuario,
                    chamado.atendimento_notas,
                )

            db.session.commit()
            if status_fechado(chamado.status) and not status_fechado(status_antes):
                _avisar_finalizacao_ticket(
                    chamado,
                    aviso_usuario,
                    chamado.atendimento_notas or chamado.observacoes,
                )
            if reagendou:
                _avisar_reagendamento_ticket(
                    chamado,
                    user,
                    chamado.observacoes or chamado.atendimento_notas,
                )
            flash('Chamado atualizado com sucesso!', 'success')
            return redirect(url_for('main.listar_chamados'))

        except Exception as e:
            flash(f'Erro ao atualizar chamado: {str(e)}', 'error')
            db.session.rollback()

    editor = Usuario.query.get(session['user_id'])
    pode_atribuir = usuario_pode_atribuir_chamado(editor)
    tecnico_vinculado_id = _tecnico_id_do_usuario(
        getattr(chamado, 'atribuido_usuario_id', None)
    )
    return render_template(
        'editar_chamado.html',
        chamado=chamado,
        clientes=clientes,
        mesas=mesas_ativas(),
        pode_atribuir=pode_atribuir,
        tecnicos_destino=_tecnicos_para_atribuir() if pode_atribuir else [],
        tecnico_vinculado_id=tecnico_vinculado_id,
        tecnico_vinculado_nome=(
            chamado.atribuido.nome if getattr(chamado, 'atribuido', None) else ''
        ),
    )

@main.route('/clientes')
@login_required
def listar_clientes():
    """Lista todos os clientes (cadastro unificado portal/chamados/nutrição)."""
    user = Usuario.query.get(session['user_id'])
    if not _pode_gerenciar_clientes(user):
        flash('Você não tem permissão para gerenciar clientes.', 'error')
        return redirect(url_for('main.inicio'))
    clientes = Cliente.query.order_by(Cliente.data_criacao.desc()).all()
    return render_template('clientes.html', clientes=clientes)


@main.route('/novo_cliente', methods=['GET', 'POST'])
@login_required
def novo_cliente():
    """Criar novo cliente"""
    user = Usuario.query.get(session['user_id'])
    if not _pode_gerenciar_clientes(user):
        if _wants_json():
            return jsonify({'ok': False, 'message': 'Sem permissão para gerenciar clientes.'}), 403
        flash('Você não tem permissão para gerenciar clientes.', 'error')
        return redirect(url_for('main.inicio'))
    if request.method == 'POST':
        try:
            cliente = Cliente(
                nome=request.form['nome'],
                endereco=request.form.get('endereco') or '',
                telefone=request.form.get('telefone') or '',
                email=(request.form.get('email') or '').strip() or None,
                responsavel=request.form.get('responsavel') or '',
                telefone_responsavel=request.form.get('telefone_responsavel') or '',
                habilitado_chamados=request.form.get('habilitado_chamados') == 'on',
                habilitado_nutricao=request.form.get('habilitado_nutricao') == 'on',
            )

            db.session.add(cliente)
            db.session.commit()

            if _wants_json():
                return jsonify({
                    'ok': True,
                    'message': 'Cliente criado com sucesso!',
                    'cliente': _cliente_payload(cliente),
                })
            flash('Cliente criado com sucesso!', 'success')
            return redirect(url_for('main.listar_clientes'))

        except Exception as e:
            db.session.rollback()
            if _wants_json():
                return jsonify({'ok': False, 'message': str(e)}), 400
            flash(f'Erro ao criar cliente: {str(e)}', 'error')

    return render_template('novo_cliente.html')


@main.route('/clientes/<int:id>/editar', methods=['GET', 'POST'])
@login_required
def editar_cliente(id):
    """Editar cliente existente"""
    user = Usuario.query.get(session['user_id'])
    if not _pode_gerenciar_clientes(user):
        if _wants_json():
            return jsonify({'ok': False, 'message': 'Sem permissão para gerenciar clientes.'}), 403
        flash('Você não tem permissão para gerenciar clientes.', 'error')
        return redirect(url_for('main.inicio'))
    cliente = Cliente.query.get_or_404(id)

    if request.method == 'POST':
        try:
            cliente.nome = request.form['nome']
            cliente.endereco = request.form.get('endereco') or ''
            cliente.telefone = request.form.get('telefone') or ''
            cliente.email = (request.form.get('email') or '').strip() or None
            cliente.responsavel = request.form.get('responsavel') or ''
            cliente.telefone_responsavel = request.form.get('telefone_responsavel') or ''
            cliente.habilitado_chamados = request.form.get('habilitado_chamados') == 'on'
            cliente.habilitado_nutricao = request.form.get('habilitado_nutricao') == 'on'

            db.session.commit()
            if _wants_json():
                return jsonify({
                    'ok': True,
                    'message': 'Cliente atualizado com sucesso!',
                    'cliente': _cliente_payload(cliente),
                })
            flash('Cliente atualizado com sucesso!', 'success')
            return redirect(url_for('main.listar_clientes'))

        except Exception as e:
            db.session.rollback()
            if _wants_json():
                return jsonify({'ok': False, 'message': str(e)}), 400
            flash(f'Erro ao atualizar cliente: {str(e)}', 'error')

    return render_template('editar_cliente.html', cliente=cliente)


@main.route('/clientes/<int:id>/excluir', methods=['POST', 'DELETE'])
@login_required
def excluir_cliente(id):
    """Exclui cliente do cadastro unificado (portal / chamados / nutrição)."""
    user = Usuario.query.get(session['user_id'])
    if not _pode_gerenciar_clientes(user):
        if _wants_json():
            return jsonify({'ok': False, 'message': 'Sem permissão para gerenciar clientes.'}), 403
        flash('Você não tem permissão para gerenciar clientes.', 'error')
        return redirect(url_for('main.inicio'))
    cliente = Cliente.query.get_or_404(id)
    try:
        _excluir_cliente(cliente)
        if _wants_json():
            return jsonify({'ok': True, 'message': 'Cliente excluído com sucesso.', 'id': id})
        flash('Cliente excluído com sucesso.', 'success')
        return redirect(url_for('main.listar_clientes'))
    except ValueError as e:
        db.session.rollback()
        if _wants_json():
            return jsonify({'ok': False, 'message': str(e)}), 400
        flash(str(e), 'error')
        return redirect(url_for('main.listar_clientes'))
    except IntegrityError:
        db.session.rollback()
        msg = 'Não é possível excluir este cliente porque há registros vinculados.'
        if _wants_json():
            return jsonify({'ok': False, 'message': msg}), 400
        flash(msg, 'error')
        return redirect(url_for('main.listar_clientes'))
    except Exception as e:
        db.session.rollback()
        if _wants_json():
            return jsonify({'ok': False, 'message': str(e)}), 400
        flash(str(e), 'error')
        return redirect(url_for('main.listar_clientes'))


def _payload_campanha(chamado, user=None):
    return {
        'id': chamado.id,
        'numero_chamado': chamado.numero_chamado,
        'cliente': chamado.cliente.nome if chamado.cliente else '—',
        'titulo': _titulo_chamado(chamado),
        'status': chamado.status,
        'url': url_for('main.listar_chamados', atender=chamado.id),
        'atendente_id': getattr(chamado, 'atendente_id', None),
        'atendente_nome': _nome_atendente(chamado),
        'pode_finalizar': bool(
            user and _gestor_de_chamados(user) and not status_fechado(chamado.status)
        ),
    }


def _tem_chamado_atribuido_aguardando(user):
    """Técnico sem mesa também ouve o toque do chamado atribuído a ele."""
    if not user:
        return False
    return db.session.query(Chamado.id).filter(
        Chamado.atribuido_usuario_id == user.id,
        Chamado.status == STATUS_CAMPANHA_AGUARDANDO,
    ).first() is not None


@main.route('/api/chamados/campanha')
def api_campanha_ticket():
    """Tickets novos e ainda sem atendimento para campainha enquanto técnico/supervisor/gestor está logado."""
    vazio = {'ok': False, 'enabled': False, 'campanhas': [], 'pendentes': [], 'retomados': [], 'latest_id': 0}
    if 'user_id' not in session:
        vazio['ok'] = False
        return jsonify(vazio), 401
    _reabrir_reagendados_do_dia()
    user = Usuario.query.get(session['user_id'])
    if not _recebe_campanha_ticket(user) and not _tem_chamado_atribuido_aguardando(user):
        vazio['ok'] = True
        return jsonify(vazio)
    after_id = request.args.get('after_id', type=int) or 0
    latest = db.session.query(func.max(Chamado.id)).scalar() or 0
    filtros = [
        ~Chamado.status.in_(STATUS_FECHADOS),
        Chamado.status != STATUS_AGUARDANDO_INTEGRACAO,
    ]
    if after_id > 0:
        filtros.append(Chamado.id > after_id)
    else:
        corte = datetime.utcnow() - timedelta(minutes=CAMPANHA_TICKET_JANELA_MIN)
        filtros.append(Chamado.data_criacao >= corte)
    rows = (
        Chamado.query.options(joinedload(Chamado.cliente))
        .filter(*filtros)
        .order_by(Chamado.id.desc())
        .limit(24)
        .all()
    )
    campanhas = [
        _payload_campanha(chamado, user)
        for chamado in rows
        if _usuario_toca_mesa(user, chamado.mesa_id, chamado)
    ][:8]
    watch_ids = []
    for part in (request.args.get('ids') or '').split(','):
        part = part.strip()
        if part.isdigit():
            watch_ids.append(int(part))
        if len(watch_ids) >= 30:
            break
    pendentes = []
    if watch_ids:
        watch_rows = (
            Chamado.query.options(joinedload(Chamado.cliente))
            .filter(
                Chamado.id.in_(watch_ids),
                Chamado.status == STATUS_CAMPANHA_AGUARDANDO,
            )
            .order_by(Chamado.id.desc())
            .all()
        )
        pendentes = [
            _payload_campanha(chamado, user)
            for chamado in watch_rows
            if _usuario_toca_mesa(user, chamado.mesa_id, chamado)
        ]
    retomados_rows = (
        Chamado.query.options(joinedload(Chamado.cliente), joinedload(Chamado.atendente))
        .filter(
            Chamado.status == STATUS_CAMPANHA_AGUARDANDO,
            or_(
                and_(
                    Chamado.atendente_id.isnot(None),
                    Chamado.atendendo_em.is_(None),
                ),
                Chamado.retomar_toque_em.isnot(None),
            ),
        )
        .order_by(Chamado.id.desc())
        .limit(24)
        .all()
    )
    retomados = [
        _payload_campanha(chamado, user)
        for chamado in retomados_rows
        if _usuario_toca_mesa(user, chamado.mesa_id, chamado)
    ]
    return jsonify({
        'ok': True,
        'enabled': True,
        'latest_id': latest,
        'campanhas': campanhas,
        'pendentes': pendentes,
        'retomados': retomados,
    })


@main.route('/api/chamados/<int:id>/status', methods=['POST'])
@login_required
def atualizar_status(id):
    """API para atualizar status do chamado"""
    try:
        chamado = Chamado.query.get_or_404(id)
        status_antes = chamado.status
        novo_status = request.json.get('status')

        chamado.status = novo_status
        if status_fechado(novo_status):
            _marcar_conclusao(chamado)

        user = Usuario.query.get(session.get('user_id'))
        if status_fechado(chamado.status) and not status_fechado(status_antes):
            registrar_conhecimento_finalizacao(
                chamado,
                user,
                chamado.atendimento_notas,
            )

        db.session.commit()
        if status_fechado(chamado.status) and not status_fechado(status_antes):
            _avisar_finalizacao_ticket(
                chamado,
                user,
                chamado.atendimento_notas,
            )

        return jsonify({
            'success': True,
            'message': 'Status atualizado com sucesso'
        })

    except Exception as e:
        db.session.rollback()
        return jsonify({
            'success': False,
            'message': str(e)
        }), 400


@main.route('/api/chamados/<int:id>/atender', methods=['GET', 'POST'])
@login_required
def atender_chamado(id):
    """Consulta e grava atendimento do técnico (notas, foto, status, encaminhamento)."""
    chamado = Chamado.query.options(
        joinedload(Chamado.cliente),
        joinedload(Chamado.encaminhado_por),
        joinedload(Chamado.atendente),
        joinedload(Chamado.atribuido),
    ).get_or_404(id)
    user = Usuario.query.get(session['user_id'])
    if request.method == 'GET':
        if not user:
            return jsonify({'ok': False, 'message': 'Sessão inválida.'}), 401
        if not status_fechado(chamado.status):
            bloqueio = _bloqueio_atendimento(chamado, user)
            if bloqueio:
                return jsonify({
                    'ok': False,
                    'message': bloqueio,
                    'atendente_id': chamado.atendente_id,
                    'atendente_nome': _nome_atendente(chamado),
                }), 409
            _assumir_chamado(chamado, user)
            db.session.refresh(chamado)
        return jsonify({'ok': True, 'chamado': _chamado_atender_payload(chamado, user)})

    if not user:
        return jsonify({'ok': False, 'message': 'Sessão inválida.'}), 401
    bloqueio = _bloqueio_atendimento(chamado, user)
    if bloqueio:
        return jsonify({'ok': False, 'message': bloqueio}), 409
    if not chamado.atendente_id:
        chamado.atendente_id = user.id
        chamado.atendendo_em = now_brasilia()
    chamado.retomar_toque_em = None
    _marcar_inicio_atendimento(chamado)

    troca = None
    acao = (request.form.get('acao') or 'salvar').strip().lower()
    status_antes = chamado.status
    notas = (request.form.get('atendimento_notas') or '').strip()
    instrucoes = (request.form.get('instrucoes') or '').strip()
    setor = normalizar_setor_chamado(request.form.get('setor_destino'))
    aguardar_peca = request.form.get('aguardar_peca') in ('1', 'on', 'true', 'sim')
    status_form = (request.form.get('status') or '').strip()
    pode_devolver = _pode_devolver(chamado, user)
    origem = _setor_origem_atual(chamado)
    arquivos_conserto = _arquivos_request('fotos', 'foto')
    arquivos_enc = _arquivos_request('fotos_encaminhar', 'fotos_encaminhamento')
    hop_tipo = None
    hop_de = ''
    hop_para = ''
    atendimento_status = None
    nome_tecnico_destino = ''

    if aguardar_peca:
        setor = SETOR_COMPRAS

    def _exige_servico():
        if not notas:
            return 'Informe o que foi consertado.'
        tem_foto = any(
            arq and getattr(arq, 'filename', None) for arq in arquivos_conserto
        )
        if not tem_foto:
            return 'Anexe a foto do serviço realizado.'
        return None

    credito_id = user.id
    aviso_usuario = user
    if acao == 'finalizar' and not pode_devolver:
        raw_fin = (request.form.get('tecnico_finalizar_id') or '').strip()
        if raw_fin:
            if not usuario_pode_atribuir_chamado(user):
                return jsonify({
                    'ok': False,
                    'message': (
                        'Você não tem permissão para finalizar como outro técnico. '
                        'Marque Atribuir no cadastro do técnico, gestor ou assistente.'
                    ),
                }), 400
            try:
                tec_fin = _tecnico_cadastrado_com_acesso(
                    raw_fin, 'Selecione o técnico para finalizar.',
                )
            except ValueError as exc:
                return jsonify({'ok': False, 'message': str(exc)}), 400
            credito_id = tec_fin.usuario_id
            aviso_usuario = Usuario.query.get(credito_id) or user
        elif (
            getattr(chamado, 'atribuido_usuario_id', None)
            and chamado.atribuido_usuario_id != user.id
            and not usuario_pode_atribuir_chamado(user)
        ):
            credito_id = chamado.atribuido_usuario_id
            aviso_usuario = Usuario.query.get(credito_id) or user

    tecnico_dest = (request.form.get('tecnico_destino_id') or '').strip()
    from integracao_manutencao import setor_vai_integracao
    setor_api = setor_vai_integracao(setor) if acao == 'encaminhar' and not aguardar_peca else ''
    encaminhou_tecnico = False
    if setor_api:
        tecnico_dest = ''
    if acao == 'encaminhar' and tecnico_dest and not aguardar_peca:
        try:
            de_setor, nome_tecnico_destino = _atribuir_chamado_a_tecnico(
                chamado, user, tecnico_dest, instrucoes,
            )
        except ValueError as exc:
            db.session.rollback()
            return jsonify({'ok': False, 'message': str(exc)}), 400
        hop_tipo = TIPO_HOP_ENCAMINHAR
        hop_de, hop_para = de_setor, (nome_tecnico_destino or 'Técnico')[:40]
        instrucoes = chamado.encaminhamento_instrucoes or instrucoes
        encaminhou_tecnico = True
    elif acao == 'encaminhar':
        if aguardar_peca:
            setor = SETOR_COMPRAS
        if not setor:
            return jsonify({'ok': False, 'message': 'Selecione o setor para encaminhar.'}), 400
        if not instrucoes:
            instrucoes = chamado.encaminhamento_instrucoes or ''
        if not instrucoes:
            instrucoes = 'Aguardar peça' if aguardar_peca else ''
        if not instrucoes:
            return jsonify({'ok': False, 'message': 'Informe o que precisa fazer.'}), 400
        if pode_devolver and aguardar_peca:
            erro = _exige_servico()
            if erro:
                return jsonify({'ok': False, 'message': erro}), 400
        de_setor = _setor_atuacao(user, chamado)
        chamado.setor_origem = de_setor or chamado.setor_origem
        chamado.setor_destino = setor
        chamado.encaminhamento_instrucoes = instrucoes
        chamado.encaminhado_por_id = user.id
        chamado.encaminhado_em = datetime.utcnow()
        if setor_api:
            chamado.status = STATUS_AGUARDANDO_INTEGRACAO
        else:
            chamado.status = STATUS_AGUARDAR_PECA if aguardar_peca else STATUS_ENCAMINHADO
        hop_tipo = TIPO_HOP_PECA if aguardar_peca else TIPO_HOP_ENCAMINHAR
        hop_de, hop_para = de_setor, setor
    elif acao == 'finalizar':
        if pode_devolver:
            dest_voltar = origem
            if not dest_voltar:
                return jsonify({
                    'ok': False,
                    'message': (
                        'Não foi possível identificar o setor que encaminhou. '
                        'Cadastre o setor de origem (ex.: Informática) em Acessos.'
                    ),
                }), 400
            erro = _exige_servico()
            if erro:
                return jsonify({'ok': False, 'message': erro}), 400
            de_setor = _setor_atuacao(user, chamado)
            chamado.setor_origem = de_setor
            chamado.setor_destino = dest_voltar
            chamado.encaminhado_por_id = user.id
            chamado.encaminhado_em = datetime.utcnow()
            chamado.status = STATUS_DEVOLVIDO
            chamado.data_conclusao = None
            hop_tipo = TIPO_HOP_DEVOLVER
            hop_de, hop_para = de_setor, dest_voltar
            atendimento_status = STATUS_ATENDIDO
        else:
            chamado.status = STATUS_ATENDIDO
            chamado.atendente_id = credito_id
            if credito_id != user.id:
                chamado.atribuido_usuario_id = credito_id
    else:
        if aguardar_peca:
            chamado.status = STATUS_AGUARDAR_PECA
        elif status_form:
            if not (pode_devolver and status_fechado(status_form)):
                chamado.status = status_form
        if setor and not pode_devolver:
            chamado.setor_destino = setor
            chamado.encaminhamento_instrucoes = instrucoes or chamado.encaminhamento_instrucoes
            if not chamado.encaminhado_por_id:
                chamado.encaminhado_por_id = user.id
                chamado.encaminhado_em = datetime.utcnow()
        if tecnico_dest and not aguardar_peca and usuario_pode_atribuir_chamado(user):
            try:
                tec_dest = _tecnico_cadastrado_com_acesso(
                    tecnico_dest, 'Selecione o técnico para atribuir.',
                )
            except ValueError as exc:
                db.session.rollback()
                return jsonify({'ok': False, 'message': str(exc)}), 400
            if tec_dest.usuario_id != getattr(chamado, 'atribuido_usuario_id', None):
                try:
                    de_setor, nome_tecnico_destino = _atribuir_chamado_a_tecnico(
                        chamado, user, tecnico_dest, instrucoes, manter_status=True,
                    )
                except ValueError as exc:
                    db.session.rollback()
                    return jsonify({'ok': False, 'message': str(exc)}), 400
                hop_tipo = TIPO_HOP_ENCAMINHAR
                hop_de, hop_para = de_setor, (nome_tecnico_destino or 'Técnico')[:40]
                instrucoes = chamado.encaminhamento_instrucoes or instrucoes
                encaminhou_tecnico = True

    reagendou = False
    if chamado.status == STATUS_REAGENDADO:
        try:
            dia_reag = _exigir_data_reagendamento(request.form.get('data_reagendamento'))
        except ValueError as exc:
            db.session.rollback()
            return jsonify({'ok': False, 'message': str(exc)}), 400
        if status_antes != STATUS_REAGENDADO or chamado.data_reagendamento != dia_reag:
            reagendou = True
        chamado.data_reagendamento = dia_reag
    if chamado.status in STATUS_SILENCIA_TOQUE:
        chamado.atendendo_em = None

    chamado.atendimento_notas = notas or chamado.atendimento_notas
    if chamado.status == STATUS_DEVOLVIDO:
        chamado.data_conclusao = None
    elif status_fechado(chamado.status):
        _marcar_conclusao(chamado)
    if acao in ('finalizar', 'encaminhar'):
        chamado.atendendo_em = None
        if not chamado.atendente_id:
            chamado.atendente_id = user.id
    if setor_api:
        chamado.atribuido_usuario_id = None
        chamado.atendente_id = None
        chamado.atendendo_em = None

    pendencia_aberta = not status_fechado(chamado.status)
    usuario_atendimento = user.id
    if acao == 'finalizar' and not pode_devolver:
        usuario_atendimento = credito_id
    elif nome_tecnico_destino:
        usuario_atendimento = chamado.atendente_id or user.id
    atendimento = ChamadoAtendimento(
        chamado_id=chamado.id,
        usuario_id=usuario_atendimento,
        o_que_foi_consertado=notas,
        status=atendimento_status or chamado.status,
        setor_destino=chamado.setor_destino,
        instrucoes=instrucoes,
        pendencia_aberta=pendencia_aberta,
    )
    db.session.add(atendimento)
    db.session.flush()

    if hop_tipo:
        db.session.add(ChamadoEncaminhamento(
            chamado_id=chamado.id,
            usuario_id=user.id,
            atendimento_id=atendimento.id,
            de_setor=hop_de or None,
            para_setor=hop_para,
            notas=notas or None,
            instrucoes=notas if hop_tipo == TIPO_HOP_DEVOLVER else instrucoes,
            tipo=hop_tipo,
            status=chamado.status,
        ))

    try:
        troca = _transferir_patrimonio(chamado, request.form.get('equipamento_estoque_id'))
        _salvar_fotos_chamado(chamado, atendimento, arquivos_conserto, TIPO_FOTO_CONSERTO)
        _salvar_fotos_chamado(chamado, atendimento, arquivos_enc, TIPO_FOTO_ENCAMINHAMENTO)
        # Debita estoque somente ao Finalizar (não em Gravar/Encaminhar).
        if acao == 'finalizar':
            _debitar_estoque_finalizar(
                chamado,
                atendimento,
                user,
                request.form.get('estoque_usos'),
            )
        if acao == 'finalizar' and status_fechado(chamado.status):
            registrar_conhecimento_finalizacao(
                chamado,
                aviso_usuario,
                chamado.atendimento_notas,
            )
        aplicar_automacoes(chamado, 'status', user, status_anterior=status_antes)
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return jsonify({'ok': False, 'message': str(exc)}), 400
    except Exception as exc:
        db.session.rollback()
        return jsonify({'ok': False, 'message': f'Erro ao gravar atendimento: {exc}'}), 400

    if encaminhou_tecnico and nome_tecnico_destino and not status_fechado(chamado.status):
        msg = 'Atribuído para %s. O chamado fica só com esse técnico.' % nome_tecnico_destino
        try:
            from whatsapp_chamados import notificar_tecnico_atribuido
            aviso_tecnico = notificar_tecnico_atribuido(chamado)
        except Exception as exc:
            print(f'Falha ao avisar técnico no WhatsApp: {exc}')
            aviso_tecnico = {'ok': False, 'error': str(exc)}
        if aviso_tecnico.get('disabled'):
            pass
        elif aviso_tecnico.get('ok'):
            msg += ' O técnico foi avisado no WhatsApp.'
        elif aviso_tecnico.get('skipped'):
            msg += ' O técnico não tem WhatsApp cadastrado.'
        else:
            msg += ' O aviso por WhatsApp ao técnico não foi enviado.'
    elif acao == 'encaminhar':
        msg = f'Encaminhado para {chamado.setor_destino}.'
    elif acao == 'finalizar' and hop_tipo == TIPO_HOP_DEVOLVER:
        msg = f'Atendido e devolvido para {chamado.setor_destino}.'
    elif acao == 'finalizar':
        if aviso_usuario and aviso_usuario.id != user.id:
            msg = 'Chamado finalizado. %s recebeu este atendimento finalizado.' % (
                aviso_usuario.nome or 'O técnico escolhido',
            )
            try:
                from whatsapp_chamados import notificar_tecnico_atendimento_finalizado
                aviso_tecnico = notificar_tecnico_atendimento_finalizado(chamado)
            except Exception as exc:
                print(f'Falha ao avisar técnico do atendimento finalizado: {exc}')
                aviso_tecnico = {'ok': False, 'error': str(exc)}
            if aviso_tecnico.get('ok'):
                msg += ' O técnico foi avisado no WhatsApp.'
            elif aviso_tecnico.get('skipped'):
                msg += ' O técnico não tem WhatsApp cadastrado.'
            else:
                msg += ' O aviso por WhatsApp ao técnico não foi enviado.'
        else:
            msg = 'Chamado finalizado.'
    elif status_fechado(chamado.status):
        msg = 'Chamado finalizado.'
        if nome_tecnico_destino:
            msg = 'Chamado finalizado. Fica com %s.' % nome_tecnico_destino
    elif chamado.status == STATUS_REAGENDADO and getattr(chamado, 'data_reagendamento', None):
        msg = 'Chamado reagendado para %s.' % chamado.data_reagendamento.strftime('%d/%m/%Y')
    else:
        msg = 'Atendimento gravado.'
    if troca:
        ruim, novo = troca
        msg = 'Patrimônio %s substituído por %s do estoque. %s' % (
            ruim.patrimonio or ruim.nome_equipamento,
            novo.patrimonio or novo.nome_equipamento,
            msg,
        )
    if status_fechado(chamado.status) and not status_fechado(status_antes):
        _avisar_finalizacao_ticket(chamado, aviso_usuario, notas)
    if reagendou:
        aviso = _avisar_reagendamento_ticket(chamado, user, notas)
        if aviso.get('ok'):
            msg += ' O solicitante foi avisado.'
        elif chamado.status == STATUS_REAGENDADO:
            msg += ' O aviso ao solicitante não foi enviado.'
    if acao == 'encaminhar' and setor_api:
        try:
            from integracao_manutencao import enviar_encaminhamento
            aviso_api = enviar_encaminhamento(chamado, user, atendimento)
        except Exception as exc:
            aviso_api = {'ok': False, 'erro': str(exc)}
        if aviso_api.get('ok'):
            if aviso_api.get('duplicado'):
                msg += ' A OS já estava na integração. A situação foi atualizada.'
            else:
                msg += ' Enviado à integração (MeuSGS). Fica aguardando retorno, piscando vermelho.'
        else:
            msg += ' Não foi enviado à integração: %s' % (aviso_api.get('erro') or 'falha')
    return jsonify({
        'ok': True,
        'success': True,
        'message': msg,
        'chamado': _chamado_atender_payload(chamado, user),
    })


@main.route('/api/chamados/<int:id>/liberar-atendimento', methods=['POST'])
@login_required
def liberar_atendimento_chamado(id):
    """Fecha o modal sem finalizar.

    Sem gravação, o chamado volta para a mesa e o toque recomeça.
    Com gravação, continua com o técnico e o toque volta para ele.
    """
    chamado = Chamado.query.get_or_404(id)
    user = Usuario.query.get(session['user_id'])
    if not user:
        return jsonify({'ok': False, 'message': 'Sessão inválida.'}), 401
    if not _liberar_sessao_atendimento(chamado, user):
        return jsonify({
            'ok': False,
            'message': 'Só quem está atendendo pode liberar a sessão.',
        }), 409
    return jsonify({
        'ok': True,
        'chamado': _chamado_atender_payload(chamado, user),
    })


def _parse_estoque_usos(raw):
    """Normaliza lista [{estoque_id, quantidade}] a partir de JSON do formulário."""
    if raw is None or raw == '':
        return []
    if isinstance(raw, (list, tuple)):
        data = raw
    else:
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            raise ValueError('Lista de produtos do estoque inválida.')
    if not isinstance(data, list):
        raise ValueError('Lista de produtos do estoque inválida.')
    agregados = {}
    for item in data:
        if not isinstance(item, dict):
            raise ValueError('Item de estoque inválido.')
        try:
            eid = int(item.get('estoque_id') or item.get('id'))
            qtd = int(item.get('quantidade'))
        except (TypeError, ValueError):
            raise ValueError('Produto ou quantidade de estoque inválidos.')
        if eid <= 0 or qtd <= 0:
            raise ValueError('Quantidade de estoque deve ser maior que zero.')
        agregados[eid] = agregados.get(eid, 0) + qtd
    return [{'estoque_id': eid, 'quantidade': qtd} for eid, qtd in agregados.items()]


def _debitar_estoque_finalizar(chamado, atendimento, user, raw_usos):
    """Persiste usos e debita ChamadoEstoque.quantidade na mesma transação."""
    usos = _parse_estoque_usos(raw_usos)
    if not usos:
        return
    for uso in usos:
        item = (
            ChamadoEstoque.query
            .filter_by(id=uso['estoque_id'])
            .with_for_update()
            .first()
        )
        if not item:
            raise ValueError(f'Produto de estoque #{uso["estoque_id"]} não encontrado.')
        disponivel = int(item.quantidade or 0)
        qtd = int(uso['quantidade'])
        if qtd > disponivel:
            raise ValueError(
                f'Estoque insuficiente para "{item.produto}": '
                f'solicitado {qtd}, disponível {disponivel}.'
            )
        item.quantidade = disponivel - qtd
        db.session.add(ChamadoEstoqueUso(
            chamado_id=chamado.id,
            atendimento_id=atendimento.id if atendimento else None,
            estoque_id=item.id,
            quantidade=qtd,
            usuario_id=user.id if user else None,
            created_at=now_brasilia(),
        ))


def _redir_usuarios_portal():
    flash('Cadastro de usuários e permissões fica em Acessos, na tela principal do portal.', 'info')
    return redirect(url_for('main.inicio'))


@main.route('/usuarios')
@login_required
def listar_usuarios():
    """Usuários do módulo Chamados: centralizado em Acessos na home."""
    return _redir_usuarios_portal()


@main.route('/novo_usuario', methods=['GET', 'POST'])
@login_required
def novo_usuario():
    """Usuários do módulo Chamados: centralizado em Acessos na home."""
    return _redir_usuarios_portal()


@main.route('/usuarios/<int:id>/editar', methods=['GET', 'POST'])
@login_required
def editar_usuario(id):
    """Usuários do módulo Chamados: centralizado em Acessos na home."""
    return _redir_usuarios_portal()


@main.route('/tecnicos', methods=['GET'])
@login_required
def tecnicos():
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'tecnicos'):
        flash('Você não tem permissão para acessar Técnicos.', 'error')
        return redirect(url_for('main.inicio'))
    setores = ChamadoSetor.query.order_by(ChamadoSetor.nome).all()
    mesas = MesaServico.query.order_by(MesaServico.nome).all()
    tecnicos_list = (
        ChamadoTecnico.query
        .options(joinedload(ChamadoTecnico.setor), joinedload(ChamadoTecnico.mesas))
        .order_by(ChamadoTecnico.nome)
        .all()
    )
    return render_template(
        'tecnicos.html',
        setores=setores,
        mesas=mesas,
        tecnicos=tecnicos_list,
        funcoes=FUNCOES_TECNICO,
        funcoes_mesa_multipla=sorted(FUNCOES_MESA_MULTIPLA),
        funcoes_pode_atribuir=sorted(FUNCOES_PODE_ATRIBUIR),
    )


def _tecnicos_para_atribuir():
    """Técnicos ativos com login, para o select de atribuição."""
    return (
        ChamadoTecnico.query
        .filter(
            ChamadoTecnico.ativo == True,  # noqa: E712
            ChamadoTecnico.usuario_id.isnot(None),
        )
        .order_by(ChamadoTecnico.nome.asc())
        .all()
    )


def _tecnico_cadastrado_com_acesso(tecnico_id_raw, mensagem_vazio):
    """Técnico ativo, com login, a partir do id do cadastro."""
    raw = str(tecnico_id_raw or '').strip()
    if not raw.isdigit():
        raise ValueError(mensagem_vazio)
    tec = ChamadoTecnico.query.get(int(raw))
    if not tec or not tec.ativo or not tec.usuario_id:
        raise ValueError('Selecione um técnico cadastrado com acesso ao sistema.')
    return tec


def _tecnico_id_do_usuario(usuario_id):
    """Id do cadastro de técnico ativo ligado a esse acesso."""
    if not usuario_id:
        return None
    tec = (
        ChamadoTecnico.query
        .filter(
            ChamadoTecnico.usuario_id == usuario_id,
            ChamadoTecnico.ativo == True,  # noqa: E712
        )
        .order_by(ChamadoTecnico.id.asc())
        .first()
    )
    return tec.id if tec else None


def _atribuir_chamado_a_tecnico(chamado, user, tecnico_id_raw, instrucoes, manter_status=False):
    """Atribui o chamado a qualquer técnico cadastrado e tira da fila dos outros.

    Com manter_status, Reagendado e Atendido permanecem. Em Andamento vira
    Pendente para o técnico escolhido passar a ouvir o toque.
    """
    if not usuario_pode_atribuir_chamado(user):
        raise ValueError(
            'Você não tem permissão para atribuir chamado. '
            'Marque a permissão no cadastro do técnico, gestor ou assistente.'
        )
    tec = _tecnico_cadastrado_com_acesso(
        tecnico_id_raw, 'Selecione o técnico para atribuir.',
    )
    texto = (instrucoes or '').strip()
    if not texto:
        raise ValueError('Informe o que precisa fazer.')
    de_setor = _setor_atuacao(user, chamado)
    chamado.setor_origem = de_setor or chamado.setor_origem
    chamado.setor_destino = None
    chamado.encaminhamento_instrucoes = texto
    chamado.encaminhado_por_id = user.id
    chamado.encaminhado_em = datetime.utcnow()
    chamado.atribuido_usuario_id = tec.usuario_id
    chamado.atendente_id = tec.usuario_id
    chamado.atendendo_em = None
    chamado.abertura_atendimento_id = None
    if not manter_status or (chamado.status or '') in (STATUS_EM_ANDAMENTO, ''):
        # Fica aguardando o técnico: o toque continua para ele até abrir o chamado.
        chamado.status = STATUS_CAMPANHA_AGUARDANDO
    return de_setor, (tec.nome or 'Técnico')


@main.route('/tecnicos/tecnico/<int:tid>/atribuir', methods=['POST'])
@login_required
def alternar_atribuir_tecnico(tid):
    """Liga ou desliga a permissão de atribuir chamado no cadastro."""
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'tecnicos'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    t = ChamadoTecnico.query.get_or_404(tid)
    funcao = (t.funcao or '').strip().lower()
    if funcao not in FUNCOES_PODE_ATRIBUIR:
        return jsonify({
            'ok': False,
            'error': 'Só técnico, gestor ou assistente pode receber esta permissão.',
        }), 400
    data = request.get_json(silent=True) or {}
    if 'pode_atribuir' in data:
        t.pode_atribuir = _parse_pode_atribuir(data, funcao)
    else:
        t.pode_atribuir = not bool(t.pode_atribuir)
    db.session.commit()
    return jsonify(_tecnico_json(t))


def _pode_gerenciar_chamado_setor(user):
    if not user:
        return False
    return any(
        user.tem_menu('chamados', chave)
        for chave in (
            'tecnicos',
            'equipamentos',
            'recursos',
            'cameras',
            'portoes',
            'telefones_ramais',
        )
    )


def _renomear_chamado_setor(sid, nome):
    nome = (nome or '').strip()
    if not nome:
        raise ValueError('Informe o nome do setor.')
    if len(nome) > 80:
        raise ValueError('Nome muito longo (máximo 80 caracteres).')
    s = ChamadoSetor.query.get(sid)
    if not s:
        raise ValueError('Setor não encontrado.')
    outro = ChamadoSetor.query.filter(ChamadoSetor.nome == nome, ChamadoSetor.id != sid).first()
    if outro:
        raise ValueError('Setor já cadastrado.')
    antigo = s.nome
    s.nome = nome
    if antigo != nome:
        Equipamento.query.filter_by(setor=antigo).update({Equipamento.setor: nome}, synchronize_session=False)
    db.session.commit()
    return s


def _excluir_chamado_setor(sid):
    s = ChamadoSetor.query.get(sid)
    if not s:
        raise ValueError('Setor não encontrado.')
    usos = []
    if ChamadoTecnico.query.filter_by(setor_id=sid).first():
        usos.append('técnicos')
    if ChamadoCamera.query.filter_by(setor_id=sid).first():
        usos.append('câmeras')
    if ChamadoRamal.query.filter_by(setor_id=sid).first():
        usos.append('ramais')
    if ChamadoPortao.query.filter_by(setor_id=sid).first():
        usos.append('portões')
    if Chamado.query.filter_by(setor_tecnico_id=sid).first():
        usos.append('chamados')
    if Equipamento.query.filter_by(setor=s.nome).first():
        usos.append('equipamentos')
    if usos:
        raise ValueError(
            'Não é possível excluir: há ' + ', '.join(usos) + ' vinculados a este setor.'
        )
    db.session.delete(s)
    db.session.commit()


@main.route('/chamados/setores/<int:sid>/editar', methods=['POST'])
@login_required
def editar_chamado_setor(sid):
    user = Usuario.query.get(session['user_id'])
    if not _pode_gerenciar_chamado_setor(user):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    data = request.get_json(silent=True) or request.form
    try:
        s = _renomear_chamado_setor(sid, data.get('nome'))
    except ValueError as exc:
        return jsonify({'ok': False, 'error': str(exc)}), 400
    except IntegrityError:
        db.session.rollback()
        return jsonify({'ok': False, 'error': 'Setor já cadastrado.'}), 400
    return jsonify({'ok': True, 'id': s.id, 'nome': s.nome, 'ativo': s.ativo})


@main.route('/chamados/setores/<int:sid>/excluir', methods=['POST'])
@login_required
def excluir_chamado_setor(sid):
    user = Usuario.query.get(session['user_id'])
    if not _pode_gerenciar_chamado_setor(user):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    try:
        _excluir_chamado_setor(sid)
    except ValueError as exc:
        return jsonify({'ok': False, 'error': str(exc)}), 400
    return jsonify({'ok': True})


@main.route('/tecnicos/setor/adicionar', methods=['POST'])
@login_required
def adicionar_chamado_setor():
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'tecnicos'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    data = request.get_json(silent=True) or request.form
    nome = (data.get('nome') or '').strip()
    if not nome:
        return jsonify({'ok': False, 'error': 'Informe o nome do setor.'}), 400
    if ChamadoSetor.query.filter_by(nome=nome).first():
        return jsonify({'ok': False, 'error': 'Setor já cadastrado.'}), 400
    s = ChamadoSetor(nome=nome, ativo=True)
    db.session.add(s)
    db.session.commit()
    return jsonify({'ok': True, 'id': s.id, 'nome': s.nome, 'ativo': s.ativo})


@main.route('/tecnicos/setor/<int:sid>/toggle', methods=['POST'])
@login_required
def toggle_chamado_setor(sid):
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'tecnicos'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    s = ChamadoSetor.query.get_or_404(sid)
    s.ativo = not s.ativo
    db.session.commit()
    return jsonify({'ok': True, 'id': s.id, 'ativo': s.ativo})


def _tecnico_json(t):
    setor_nome = t.setor.nome if t.setor else ''
    mesas = list(t.mesas or [])
    return {
        'ok': True,
        'id': t.id,
        'nome': t.nome,
        'email': t.email or '',
        'whatsapp': t.whatsapp or '',
        'funcao': t.funcao or '',
        'funcao_label': t.funcao_label or '',
        'setor': setor_nome,
        'setor_id': t.setor_id or '',
        'mesas': [{'id': m.id, 'nome': m.nome} for m in mesas],
        'mesa_ids': [m.id for m in mesas],
        'mesas_label': t.mesas_label or '',
        'ativo': t.ativo,
        'pode_atribuir': bool(t.pode_atribuir),
        'usuario_id': t.usuario_id,
        'vinculado': bool(t.usuario_id),
    }


def _parse_pode_atribuir(data, funcao):
    """Só técnico, gestor e assistente guardam a permissão de atribuir."""
    if (funcao or '') not in FUNCOES_PODE_ATRIBUIR:
        return False
    raw = data.get('pode_atribuir')
    if isinstance(raw, bool):
        return raw
    return str(raw or '').strip().lower() in ('1', 'true', 'on', 'sim', 'yes')


def _parse_funcao_tecnico(data):
    funcao = str(data.get('funcao') or '').strip().lower()
    if not funcao:
        return None, 'Informe a função do técnico.'
    if funcao not in FUNCOES_TECNICO_KEYS:
        return None, 'Função inválida.'
    return funcao, None


def _parse_mesa_ids(data, funcao):
    raw = data.get('mesa_ids', data.get('mesa_id'))
    if isinstance(raw, list):
        parts = raw
    else:
        parts = str(raw or '').replace(';', ',').split(',')
    ids = []
    for part in parts:
        s = str(part).strip()
        if s.isdigit():
            mid = int(s)
            if mid not in ids:
                ids.append(mid)
    if (funcao or '') not in FUNCOES_MESA_MULTIPLA:
        ids = ids[:1]
    if not ids:
        return [], None
    rows = MesaServico.query.filter(MesaServico.id.in_(ids)).all()
    by_id = {m.id: m for m in rows}
    mesas = [by_id[i] for i in ids if i in by_id]
    if len(mesas) != len(ids):
        return None, 'Mesa de serviço inválida.'
    return mesas, None


def _parse_whatsapp_tecnico(data):
    from whatsapp_pesagem import normalizar_telefone, telefone_valido
    raw = str(data.get('whatsapp') or data.get('telefone') or '').strip()
    if not raw:
        return '', None
    if not telefone_valido(raw):
        return None, 'Informe um WhatsApp válido com DDD (ex.: 21988880000).'
    return normalizar_telefone(raw), None


@main.route('/tecnicos/tecnico/adicionar', methods=['POST'])
@login_required
def adicionar_chamado_tecnico():
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'tecnicos'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    data = request.get_json(silent=True) or request.form or {}
    nome = str(data.get('nome') or '').strip()
    email = _normalizar_email(data.get('email'))
    funcao, err_funcao = _parse_funcao_tecnico(data)
    whatsapp, err_whatsapp = _parse_whatsapp_tecnico(data)
    mesas, err_mesas = _parse_mesa_ids(data, funcao)
    setor_id_raw = str(data.get('setor_id') or '').strip()
    setor_id = int(setor_id_raw) if setor_id_raw.isdigit() else None
    if not nome:
        return jsonify({'ok': False, 'error': 'Informe o nome do técnico.'}), 400
    if err_funcao:
        return jsonify({'ok': False, 'error': err_funcao}), 400
    if err_whatsapp:
        return jsonify({'ok': False, 'error': err_whatsapp}), 400
    if err_mesas:
        return jsonify({'ok': False, 'error': err_mesas}), 400
    usuario_vinculado = _usuario_por_email(email)
    t = ChamadoTecnico(
        nome=nome,
        email=email,
        whatsapp=whatsapp or None,
        funcao=funcao,
        setor_id=setor_id,
        usuario_id=usuario_vinculado.id if usuario_vinculado else None,
        ativo=True,
        pode_atribuir=_parse_pode_atribuir(data, funcao),
    )
    t.mesas = mesas or []
    db.session.add(t)
    db.session.commit()
    return jsonify(_tecnico_json(t))


@main.route('/tecnicos/tecnico/<int:tid>/editar', methods=['POST'])
@login_required
def editar_chamado_tecnico(tid):
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'tecnicos'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    t = ChamadoTecnico.query.get_or_404(tid)
    data = request.get_json(silent=True) or request.form or {}
    nome = str(data.get('nome') or '').strip()
    email = _normalizar_email(data.get('email'))
    funcao, err_funcao = _parse_funcao_tecnico(data)
    whatsapp, err_whatsapp = _parse_whatsapp_tecnico(data)
    mesas, err_mesas = _parse_mesa_ids(data, funcao)
    setor_id_raw = str(data.get('setor_id') or '').strip()
    setor_id = int(setor_id_raw) if setor_id_raw.isdigit() else None
    if not nome:
        return jsonify({'ok': False, 'error': 'Informe o nome do técnico.'}), 400
    if err_funcao:
        return jsonify({'ok': False, 'error': err_funcao}), 400
    if err_whatsapp:
        return jsonify({'ok': False, 'error': err_whatsapp}), 400
    if err_mesas:
        return jsonify({'ok': False, 'error': err_mesas}), 400
    t.nome = nome
    t.email = email
    t.whatsapp = whatsapp or None
    t.funcao = funcao
    t.setor_id = setor_id
    t.pode_atribuir = _parse_pode_atribuir(data, funcao)
    t.mesas = mesas or []
    u = _usuario_por_email(email)
    t.usuario_id = u.id if u else None
    db.session.commit()
    return jsonify(_tecnico_json(t))


@main.route('/tecnicos/mesa/adicionar', methods=['POST'])
@login_required
def adicionar_mesa_tecnico():
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'tecnicos'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    data = request.get_json(silent=True) or request.form
    nome = (data.get('nome') or '').strip()[:80]
    if not nome:
        return jsonify({'ok': False, 'error': 'Informe o nome da mesa de serviço.'}), 400
    existente = MesaServico.query.filter_by(nome=nome).first()
    if existente:
        return jsonify({'ok': False, 'error': 'Mesa de serviço já cadastrada.'}), 400
    mesa = MesaServico(nome=nome, ativa=True)
    db.session.add(mesa)
    db.session.commit()
    return jsonify({'ok': True, 'id': mesa.id, 'nome': mesa.nome, 'ativa': mesa.ativa})


def _pode_mesa_tecnico(user):
    return bool(user and user.tem_menu('chamados', 'tecnicos'))


@main.route('/tecnicos/mesa/<int:mid>/editar', methods=['POST'])
@login_required
def editar_mesa_tecnico(mid):
    user = Usuario.query.get(session['user_id'])
    if not _pode_mesa_tecnico(user):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    data = request.get_json(silent=True) or request.form
    nome = (data.get('nome') or '').strip()[:80]
    if not nome:
        return jsonify({'ok': False, 'error': 'Informe o nome da mesa de serviço.'}), 400
    mesa = MesaServico.query.get_or_404(mid)
    outro = MesaServico.query.filter(MesaServico.nome == nome, MesaServico.id != mid).first()
    if outro:
        return jsonify({'ok': False, 'error': 'Mesa de serviço já cadastrada.'}), 400
    mesa.nome = nome
    db.session.commit()
    return jsonify({'ok': True, 'id': mesa.id, 'nome': mesa.nome, 'ativa': mesa.ativa})


@main.route('/tecnicos/mesa/<int:mid>/excluir', methods=['POST'])
@login_required
def excluir_mesa_tecnico(mid):
    user = Usuario.query.get(session['user_id'])
    if not _pode_mesa_tecnico(user):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    mesa = MesaServico.query.get_or_404(mid)
    usos = []
    if Chamado.query.filter_by(mesa_id=mid).first():
        usos.append('chamados')
    if ChamadoTecnicoMesa.query.filter_by(mesa_id=mid).first():
        usos.append('técnicos')
    if ChamadoAutomacao.query.filter_by(mesa_id=mid).first():
        usos.append('automações')
    if usos:
        return jsonify({
            'ok': False,
            'error': 'Não é possível excluir: há ' + ', '.join(usos) + ' vinculados a esta mesa.',
        }), 400
    db.session.delete(mesa)
    db.session.commit()
    return jsonify({'ok': True})


@main.route('/tecnicos/tecnico/<int:tid>/excluir', methods=['POST'])
@login_required
def excluir_chamado_tecnico(tid):
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'tecnicos'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    t = ChamadoTecnico.query.get_or_404(tid)
    t.mesas = []
    db.session.delete(t)
    db.session.commit()
    return jsonify({'ok': True})


@main.route('/telefones-ramais')
@login_required
def telefones_ramais():
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'telefones_ramais'):
        flash('Você não tem permissão para acessar Telefones e Ramais.', 'error')
        return redirect(url_for('main.inicio'))
    setores = ChamadoSetor.query.order_by(ChamadoSetor.nome).all()
    ramais = (
        ChamadoRamal.query
        .options(joinedload(ChamadoRamal.setor))
        .order_by(ChamadoRamal.setor_id, ChamadoRamal.nome_pessoa)
        .all()
    )
    return render_template('telefones_ramais.html', setores=setores, ramais=ramais)


@main.route('/ramais/adicionar', methods=['POST'])
@login_required
def adicionar_ramal():
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'telefones_ramais'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    data = request.get_json(silent=True) or request.form
    setor_id = (data.get('setor_id') or '').strip()
    nome_pessoa = (data.get('nome_pessoa') or '').strip()
    numero_ramal = (data.get('numero_ramal') or '').strip()
    if not setor_id or not nome_pessoa or not numero_ramal:
        return jsonify({'ok': False, 'error': 'Setor, nome e ramal são obrigatórios.'}), 400
    if not setor_id.isdigit():
        return jsonify({'ok': False, 'error': 'Setor inválido.'}), 400
    r = ChamadoRamal(
        setor_id=int(setor_id),
        nome_pessoa=nome_pessoa,
        numero_ramal=numero_ramal,
        nome_equipamento=(data.get('nome_equipamento') or '').strip() or None,
        login=(data.get('login') or '').strip() or None,
        senha=(data.get('senha') or '').strip() or None,
        endereco_configuracao=(data.get('endereco_configuracao') or '').strip() or None,
        ativo=(data.get('ativo') in (True, 'true', '1', 'on', 1)),
    )
    db.session.add(r)
    db.session.commit()
    return jsonify({'ok': True, 'ramal': r.to_dict()})


@main.route('/ramais/<int:rid>/editar', methods=['POST'])
@login_required
def editar_ramal(rid):
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'telefones_ramais'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    r = ChamadoRamal.query.get_or_404(rid)
    data = request.get_json(silent=True) or request.form
    setor_id = (data.get('setor_id') or '').strip()
    nome_pessoa = (data.get('nome_pessoa') or '').strip()
    numero_ramal = (data.get('numero_ramal') or '').strip()
    if not setor_id or not nome_pessoa or not numero_ramal:
        return jsonify({'ok': False, 'error': 'Setor, nome e ramal são obrigatórios.'}), 400
    if not setor_id.isdigit():
        return jsonify({'ok': False, 'error': 'Setor inválido.'}), 400
    r.setor_id = int(setor_id)
    r.nome_pessoa = nome_pessoa
    r.numero_ramal = numero_ramal
    r.nome_equipamento = (data.get('nome_equipamento') or '').strip() or None
    r.login = (data.get('login') or '').strip() or None
    r.senha = (data.get('senha') or '').strip() or None
    r.endereco_configuracao = (data.get('endereco_configuracao') or '').strip() or None
    r.ativo = (data.get('ativo') in (True, 'true', '1', 'on', 1))
    db.session.commit()
    return jsonify({'ok': True, 'ramal': r.to_dict()})


@main.route('/ramais/<int:rid>/excluir', methods=['POST'])
@login_required
def excluir_ramal(rid):
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'telefones_ramais'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    r = ChamadoRamal.query.get_or_404(rid)
    db.session.delete(r)
    db.session.commit()
    return jsonify({'ok': True})


@main.route('/ramais/setor/adicionar', methods=['POST'])
@login_required
def adicionar_setor_ramal():
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'telefones_ramais'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    data = request.get_json(silent=True) or request.form
    nome = (data.get('nome') or '').strip()
    if not nome:
        return jsonify({'ok': False, 'error': 'Informe o nome do setor.'}), 400
    if ChamadoSetor.query.filter_by(nome=nome).first():
        return jsonify({'ok': False, 'error': 'Setor já cadastrado.'}), 400
    s = ChamadoSetor(nome=nome, ativo=True)
    db.session.add(s)
    db.session.commit()
    return jsonify({'ok': True, 'id': s.id, 'nome': s.nome})


@main.route('/ramais/setor/<int:sid>/toggle', methods=['POST'])
@login_required
def toggle_setor_ramal(sid):
    """Alterna ativo/inativo do setor (mesmo ChamadoSetor de técnicos/câmeras)."""
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'telefones_ramais'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    s = ChamadoSetor.query.get_or_404(sid)
    s.ativo = not s.ativo
    db.session.commit()
    return jsonify({'ok': True, 'id': s.id, 'ativo': s.ativo})


_UPLOAD_CAMERAS = Path(__file__).resolve().parent / 'static' / 'uploads' / 'cameras'


def _salvar_imagem_camera(arquivo, camera_id=None):
    """Salva imagem de câmera em static/uploads/cameras e retorna caminho relativo."""
    if not arquivo or not getattr(arquivo, 'filename', None):
        return None
    original = secure_filename(arquivo.filename)
    if not original:
        return None
    ext = Path(original).suffix.lower()
    if ext not in _FOTO_EXTS:
        return None
    _UPLOAD_CAMERAS.mkdir(parents=True, exist_ok=True)
    prefix = f'cam_{camera_id}_' if camera_id else 'cam_'
    fname = f'{prefix}{uuid.uuid4().hex[:10]}{ext}'
    dest = _UPLOAD_CAMERAS / fname
    arquivo.save(str(dest))
    return f'uploads/cameras/{fname}'


def _remover_imagem_camera(caminho):
    if not caminho:
        return
    try:
        path = Path(__file__).resolve().parent / 'static' / caminho
        if path.is_file():
            path.unlink()
    except OSError:
        pass


@main.route('/cameras')
@login_required
def cameras():
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'cameras'):
        flash('Você não tem permissão para acessar Cadastro de Câmeras.', 'error')
        return redirect(url_for('main.inicio'))
    setores = ChamadoSetor.query.order_by(ChamadoSetor.nome).all()
    cameras_list = (
        ChamadoCamera.query
        .options(joinedload(ChamadoCamera.setor))
        .order_by(ChamadoCamera.nome)
        .all()
    )
    dvrs = sorted({
        (c.dvr or '').strip()
        for c in cameras_list
        if (c.dvr or '').strip()
    }, key=lambda s: s.lower())
    return render_template(
        'cameras.html',
        setores=setores,
        cameras=cameras_list,
        dvrs=dvrs,
    )


@main.route('/cameras/setor/adicionar', methods=['POST'])
@login_required
def adicionar_setor_camera():
    """Cadastro de setor (ChamadoSetor) a partir da página de câmeras."""
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'cameras'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    data = request.get_json(silent=True) or request.form
    nome = (data.get('nome') or '').strip()
    if not nome:
        return jsonify({'ok': False, 'error': 'Informe o nome do setor.'}), 400
    if ChamadoSetor.query.filter_by(nome=nome).first():
        return jsonify({'ok': False, 'error': 'Setor já cadastrado.'}), 400
    s = ChamadoSetor(nome=nome, ativo=True)
    db.session.add(s)
    db.session.commit()
    return jsonify({'ok': True, 'id': s.id, 'nome': s.nome, 'ativo': s.ativo})


@main.route('/cameras/setor/<int:sid>/toggle', methods=['POST'])
@login_required
def toggle_setor_camera(sid):
    """Alterna ativo/inativo do setor (mesmo ChamadoSetor dos técnicos)."""
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'cameras'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    s = ChamadoSetor.query.get_or_404(sid)
    s.ativo = not s.ativo
    db.session.commit()
    return jsonify({'ok': True, 'id': s.id, 'ativo': s.ativo})


@main.route('/cameras/adicionar', methods=['POST'])
@login_required
def adicionar_camera():
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'cameras'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    data = request.form
    nome = (data.get('nome') or '').strip()
    dvr = (data.get('dvr') or '').strip()
    setor_id = (data.get('setor_id') or '').strip()
    if not nome or not dvr or not setor_id:
        return jsonify({'ok': False, 'error': 'Nome, DVR e setor são obrigatórios.'}), 400
    if not setor_id.isdigit():
        return jsonify({'ok': False, 'error': 'Setor inválido.'}), 400
    if not ChamadoSetor.query.get(int(setor_id)):
        return jsonify({'ok': False, 'error': 'Setor não encontrado.'}), 400
    cam = ChamadoCamera(
        nome=nome,
        dvr=dvr,
        setor_id=int(setor_id),
        ativo=True,
    )
    db.session.add(cam)
    db.session.flush()
    imagem = _salvar_imagem_camera(request.files.get('imagem'), cam.id)
    if imagem:
        cam.imagem_path = imagem
    db.session.commit()
    return jsonify({'ok': True, 'camera': cam.to_dict()})


@main.route('/cameras/<int:cid>/editar', methods=['POST'])
@login_required
def editar_camera(cid):
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'cameras'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    cam = ChamadoCamera.query.get_or_404(cid)
    data = request.form
    nome = (data.get('nome') or '').strip()
    dvr = (data.get('dvr') or '').strip()
    setor_id = (data.get('setor_id') or '').strip()
    if not nome or not dvr or not setor_id:
        return jsonify({'ok': False, 'error': 'Nome, DVR e setor são obrigatórios.'}), 400
    if not setor_id.isdigit():
        return jsonify({'ok': False, 'error': 'Setor inválido.'}), 400
    if not ChamadoSetor.query.get(int(setor_id)):
        return jsonify({'ok': False, 'error': 'Setor não encontrado.'}), 400
    cam.nome = nome
    cam.dvr = dvr
    cam.setor_id = int(setor_id)
    nova = _salvar_imagem_camera(request.files.get('imagem'), cam.id)
    if nova:
        _remover_imagem_camera(cam.imagem_path)
        cam.imagem_path = nova
    db.session.commit()
    return jsonify({'ok': True, 'camera': cam.to_dict()})


@main.route('/cameras/<int:cid>/excluir', methods=['POST'])
@login_required
def excluir_camera(cid):
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'cameras'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    cam = ChamadoCamera.query.get_or_404(cid)
    _remover_imagem_camera(cam.imagem_path)
    db.session.delete(cam)
    db.session.commit()
    return jsonify({'ok': True})


_UPLOAD_PORTOES = Path(__file__).resolve().parent / 'static' / 'uploads' / 'portoes'


def _salvar_foto_portao(arquivo, portao_id=None):
    """Salva foto de portão em static/uploads/portoes e retorna caminho relativo."""
    if not arquivo or not getattr(arquivo, 'filename', None):
        return None
    original = secure_filename(arquivo.filename)
    if not original:
        return None
    ext = Path(original).suffix.lower()
    if ext not in _FOTO_EXTS:
        return None
    _UPLOAD_PORTOES.mkdir(parents=True, exist_ok=True)
    prefix = f'port_{portao_id}_' if portao_id else 'port_'
    fname = f'{prefix}{uuid.uuid4().hex[:10]}{ext}'
    dest = _UPLOAD_PORTOES / fname
    arquivo.save(str(dest))
    return f'uploads/portoes/{fname}'


def _remover_foto_portao(caminho):
    if not caminho:
        return
    try:
        path = Path(__file__).resolve().parent / 'static' / caminho
        if path.is_file():
            path.unlink()
    except OSError:
        pass


@main.route('/portoes')
@login_required
def portoes():
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'portoes'):
        flash('Você não tem permissão para acessar Cadastro de Portões.', 'error')
        return redirect(url_for('main.inicio'))
    setores = ChamadoSetor.query.order_by(ChamadoSetor.nome).all()
    portoes_list = (
        ChamadoPortao.query
        .options(joinedload(ChamadoPortao.setor))
        .order_by(ChamadoPortao.local)
        .all()
    )
    locais = sorted({
        (p.local or '').strip()
        for p in portoes_list
        if (p.local or '').strip()
    }, key=lambda s: s.lower())
    return render_template(
        'portoes.html',
        setores=setores,
        portoes=portoes_list,
        locais=locais,
    )


@main.route('/portoes/adicionar', methods=['POST'])
@login_required
def adicionar_portao():
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'portoes'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    data = request.form
    local = (data.get('local') or '').strip()
    setor_id = (data.get('setor_id') or '').strip()
    observacoes = (data.get('observacoes') or '').strip()
    if not local or not setor_id:
        return jsonify({'ok': False, 'error': 'Local e setor são obrigatórios.'}), 400
    if not setor_id.isdigit():
        return jsonify({'ok': False, 'error': 'Setor inválido.'}), 400
    if not ChamadoSetor.query.get(int(setor_id)):
        return jsonify({'ok': False, 'error': 'Setor não encontrado.'}), 400
    portao = ChamadoPortao(
        local=local,
        setor_id=int(setor_id),
        observacoes=observacoes or None,
    )
    db.session.add(portao)
    db.session.flush()
    foto = _salvar_foto_portao(request.files.get('foto'), portao.id)
    if foto:
        portao.foto_path = foto
    db.session.commit()
    return jsonify({'ok': True, 'portao': portao.to_dict()})


@main.route('/portoes/<int:pid>/editar', methods=['POST'])
@login_required
def editar_portao(pid):
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'portoes'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    portao = ChamadoPortao.query.get_or_404(pid)
    data = request.form
    local = (data.get('local') or '').strip()
    setor_id = (data.get('setor_id') or '').strip()
    observacoes = (data.get('observacoes') or '').strip()
    if not local or not setor_id:
        return jsonify({'ok': False, 'error': 'Local e setor são obrigatórios.'}), 400
    if not setor_id.isdigit():
        return jsonify({'ok': False, 'error': 'Setor inválido.'}), 400
    if not ChamadoSetor.query.get(int(setor_id)):
        return jsonify({'ok': False, 'error': 'Setor não encontrado.'}), 400
    portao.local = local
    portao.setor_id = int(setor_id)
    portao.observacoes = observacoes or None
    nova = _salvar_foto_portao(request.files.get('foto'), portao.id)
    if nova:
        _remover_foto_portao(portao.foto_path)
        portao.foto_path = nova
    db.session.commit()
    return jsonify({'ok': True, 'portao': portao.to_dict()})


@main.route('/portoes/<int:pid>/excluir', methods=['POST'])
@login_required
def excluir_portao(pid):
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'portoes'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    portao = ChamadoPortao.query.get_or_404(pid)
    _remover_foto_portao(portao.foto_path)
    db.session.delete(portao)
    db.session.commit()
    return jsonify({'ok': True})


@main.route('/portoes/setor/adicionar', methods=['POST'])
@login_required
def adicionar_setor_portao():
    """Cadastro de setor (ChamadoSetor) a partir da página de portões."""
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'portoes'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    data = request.get_json(silent=True) or request.form
    nome = (data.get('nome') or '').strip()
    if not nome:
        return jsonify({'ok': False, 'error': 'Informe o nome do setor.'}), 400
    if ChamadoSetor.query.filter_by(nome=nome).first():
        return jsonify({'ok': False, 'error': 'Setor já cadastrado.'}), 400
    s = ChamadoSetor(nome=nome, ativo=True)
    db.session.add(s)
    db.session.commit()
    return jsonify({'ok': True, 'id': s.id, 'nome': s.nome, 'ativo': s.ativo})


@main.route('/portoes/setor/<int:sid>/toggle', methods=['POST'])
@login_required
def toggle_setor_portao(sid):
    """Alterna ativo/inativo do setor (mesmo ChamadoSetor de técnicos/câmeras)."""
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'portoes'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    s = ChamadoSetor.query.get_or_404(sid)
    s.ativo = not s.ativo
    db.session.commit()
    return jsonify({'ok': True, 'id': s.id, 'ativo': s.ativo})


def _parse_data_aquisicao(raw):
    """Parse YYYY-MM-DD date string; empty → None."""
    from datetime import datetime as _dt
    texto = (raw or '').strip()
    if not texto:
        return None
    try:
        return _dt.strptime(texto, '%Y-%m-%d').date()
    except ValueError:
        return False


@main.route('/estoque')
@login_required
def estoque():
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'estoque'):
        flash('Você não tem permissão para acessar Estoque.', 'error')
        return redirect(url_for('main.inicio'))
    itens = ChamadoEstoque.query.order_by(ChamadoEstoque.produto.asc()).all()

    produto_filtro = (request.args.get('produto') or '').strip()
    data_de = (request.args.get('data_de') or '').strip()
    data_ate = (request.args.get('data_ate') or '').strip()

    saidas_q = (
        ChamadoEstoqueUso.query
        .options(
            joinedload(ChamadoEstoqueUso.estoque),
            joinedload(ChamadoEstoqueUso.usuario),
            joinedload(ChamadoEstoqueUso.chamado).joinedload(Chamado.setor_tecnico),
            joinedload(ChamadoEstoqueUso.chamado).joinedload(Chamado.tecnico),
        )
        .order_by(ChamadoEstoqueUso.created_at.desc())
    )
    if produto_filtro:
        try:
            produto_id = int(produto_filtro)
            saidas_q = saidas_q.filter(ChamadoEstoqueUso.estoque_id == produto_id)
        except ValueError:
            # Fallback: filtra pelo nome do produto
            saidas_q = (
                saidas_q
                .join(ChamadoEstoqueUso.estoque)
                .filter(ChamadoEstoque.produto == produto_filtro)
            )
    if data_de:
        try:
            dt_de = datetime.strptime(data_de, '%Y-%m-%d')
            saidas_q = saidas_q.filter(ChamadoEstoqueUso.created_at >= dt_de)
        except ValueError:
            pass
    if data_ate:
        try:
            dt_ate = datetime.strptime(data_ate, '%Y-%m-%d') + timedelta(days=1)
            saidas_q = saidas_q.filter(ChamadoEstoqueUso.created_at < dt_ate)
        except ValueError:
            pass

    saidas = saidas_q.limit(500).all()
    produtos_filtro = itens  # todos os produtos do estoque

    return render_template(
        'estoque.html',
        itens=itens,
        saidas=saidas,
        produtos_filtro=produtos_filtro,
        filtro_produto=produto_filtro,
        filtro_data_de=data_de,
        filtro_data_ate=data_ate,
    )


@main.route('/api/estoque')
@login_required
def api_estoque():
    """JSON de produtos do estoque para o popup Consultar estoque no atendimento.

    Sempre devolve a lista completa; o filtro é feito no cliente.
    """
    itens = ChamadoEstoque.query.order_by(ChamadoEstoque.produto.asc()).all()
    return jsonify({
        'ok': True,
        'itens': [i.to_dict() for i in itens],
        'total': len(itens),
    })


@main.route('/estoque/adicionar', methods=['POST'])
@login_required
def adicionar_estoque():
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'estoque'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    data = request.get_json(silent=True) or request.form
    produto = (data.get('produto') or '').strip()
    marca = (data.get('marca') or '').strip()
    modelo = (data.get('modelo') or '').strip()
    qtd_raw = (data.get('quantidade') or '0').strip()
    if not produto:
        return jsonify({'ok': False, 'error': 'Informe o nome do produto.'}), 400
    try:
        quantidade = int(qtd_raw)
    except (TypeError, ValueError):
        return jsonify({'ok': False, 'error': 'Quantidade inválida.'}), 400
    if quantidade < 0:
        return jsonify({'ok': False, 'error': 'Quantidade não pode ser negativa.'}), 400
    data_aq = _parse_data_aquisicao(data.get('data_aquisicao'))
    if data_aq is False:
        return jsonify({'ok': False, 'error': 'Data de aquisição inválida.'}), 400
    item = ChamadoEstoque(
        produto=produto,
        marca=marca or None,
        modelo=modelo or None,
        quantidade=quantidade,
        data_aquisicao=data_aq,
    )
    db.session.add(item)
    db.session.commit()
    return jsonify({'ok': True, 'item': item.to_dict()})


@main.route('/estoque/<int:eid>/editar', methods=['POST'])
@login_required
def editar_estoque(eid):
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'estoque'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    item = ChamadoEstoque.query.get_or_404(eid)
    data = request.get_json(silent=True) or request.form
    produto = (data.get('produto') or '').strip()
    marca = (data.get('marca') or '').strip()
    modelo = (data.get('modelo') or '').strip()
    qtd_raw = (data.get('quantidade') or '0').strip()
    if not produto:
        return jsonify({'ok': False, 'error': 'Informe o nome do produto.'}), 400
    try:
        quantidade = int(qtd_raw)
    except (TypeError, ValueError):
        return jsonify({'ok': False, 'error': 'Quantidade inválida.'}), 400
    if quantidade < 0:
        return jsonify({'ok': False, 'error': 'Quantidade não pode ser negativa.'}), 400
    data_aq = _parse_data_aquisicao(data.get('data_aquisicao'))
    if data_aq is False:
        return jsonify({'ok': False, 'error': 'Data de aquisição inválida.'}), 400
    item.produto = produto
    item.marca = marca or None
    item.modelo = modelo or None
    item.quantidade = quantidade
    item.data_aquisicao = data_aq
    db.session.commit()
    return jsonify({'ok': True, 'item': item.to_dict()})


@main.route('/estoque/<int:eid>/excluir', methods=['POST'])
@login_required
def excluir_estoque(eid):
    user = Usuario.query.get(session['user_id'])
    if not user or not user.tem_menu('chamados', 'estoque'):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    item = ChamadoEstoque.query.get_or_404(eid)
    db.session.delete(item)
    db.session.commit()
    return jsonify({'ok': True})


@main.route('/equipamentos')
@login_required
def listar_equipamentos():
    """Cadastro de equipamentos (patrimônios) vinculados ao cliente."""
    equipamentos = (
        Equipamento.query.options(
            joinedload(Equipamento.cliente),
            joinedload(Equipamento.preventiva),
            selectinload(Equipamento.termos),
        )
        .order_by(Equipamento.patrimonio.asc(), Equipamento.nome_equipamento.asc())
        .all()
    )
    clientes = _clientes_para_chamados()
    setores = ChamadoSetor.query.order_by(ChamadoSetor.nome).all()
    usuarios = [
        {
            'id': u.id,
            'nome': u.nome or '',
            'email': u.email or '',
            'telefone': getattr(u, 'telefone', None) or '',
            'setor': u.setor or '',
        }
        for u in Usuario.query.filter_by(ativo=True).order_by(Usuario.nome.asc()).all()
    ]
    return render_template(
        'equipamentos.html',
        equipamentos=equipamentos,
        clientes=clientes,
        setores=setores,
        usuarios=usuarios,
        frequencias_preventiva=FREQUENCIAS_PREVENTIVA,
        tipos_equipamento=TIPOS_EQUIPAMENTO,
    )


@main.route('/equipamentos/setor/adicionar', methods=['POST'])
@login_required
def adicionar_setor_equipamento():
    """Cadastro de setor (ChamadoSetor) a partir da página de equipamentos."""
    user = Usuario.query.get(session['user_id'])
    if not user or not (
        user.tem_menu('chamados', 'equipamentos') or user.tem_menu('chamados', 'recursos')
    ):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    data = request.get_json(silent=True) or request.form
    nome = (data.get('nome') or '').strip()
    if not nome:
        return jsonify({'ok': False, 'error': 'Informe o nome do setor.'}), 400
    if ChamadoSetor.query.filter_by(nome=nome).first():
        return jsonify({'ok': False, 'error': 'Setor já cadastrado.'}), 400
    s = ChamadoSetor(nome=nome, ativo=True)
    db.session.add(s)
    db.session.commit()
    return jsonify({'ok': True, 'id': s.id, 'nome': s.nome, 'ativo': s.ativo})


@main.route('/equipamentos/setor/<int:sid>/toggle', methods=['POST'])
@login_required
def toggle_setor_equipamento(sid):
    """Alterna ativo/inativo do setor (mesmo ChamadoSetor de técnicos/câmeras/ramais)."""
    user = Usuario.query.get(session['user_id'])
    if not user or not (
        user.tem_menu('chamados', 'equipamentos') or user.tem_menu('chamados', 'recursos')
    ):
        return jsonify({'ok': False, 'error': 'Sem permissão'}), 403
    s = ChamadoSetor.query.get_or_404(sid)
    s.ativo = not s.ativo
    db.session.commit()
    return jsonify({'ok': True, 'id': s.id, 'ativo': s.ativo})


def _dados_equipamento_form(data):
    codigo = (data.get('codigo') or data.get('patrimonio') or '').strip()
    nome = (data.get('nome') or data.get('nome_equipamento') or '').strip()
    setor = (data.get('setor') or data.get('localizacao') or '').strip()
    local = (data.get('local') or '').strip()
    marca = (data.get('marca') or '').strip()
    modelo = (data.get('modelo') or '').strip()
    numero_serie = (data.get('numero_serie') or data.get('serie') or '').strip()
    cliente_raw = data.get('cliente_id')
    cliente_id = int(cliente_raw) if str(cliente_raw or '').isdigit() else None
    if not codigo:
        raise ValueError('Informe o código do equipamento.')
    if not nome:
        raise ValueError('Informe o nome do equipamento.')
    if not cliente_id:
        raise ValueError('Selecione o local (cliente).')
    cliente = Cliente.query.get(cliente_id)
    if not cliente:
        raise ValueError('Cliente inválido.')
    # Local = vínculo ao cliente: grava o nome para exibição na listagem
    local = local or (cliente.nome or '').strip() or None
    tipo = (data.get('tipo_recurso') or 'Estação').strip() or 'Estação'
    usuario = (data.get('usuario_equipamento') or data.get('usuario') or '').strip()
    ip = (data.get('ip') or '').strip()
    grupo = grupo_recurso_padrao(cliente_id)
    tipo_eq = normalizar_tipo_eq(data.get('tipo_equipamento') or data.get('tipo'))
    return {
        'patrimonio': codigo,
        'nome_equipamento': nome,
        'marca': marca or None,
        'modelo': modelo or None,
        'numero_serie': numero_serie or None,
        'setor': setor or None,
        'localizacao': setor or None,
        'local': local,
        'data_compra': _parse_data_compra(data.get('data_compra')),
        'cliente_id': cliente_id,
        'ativo': True,
        'tipo_recurso': tipo,
        'tipo_equipamento': tipo_eq,
        'grupo_id': grupo.id if grupo else None,
        'usuario_equipamento': usuario or None,
        'ip': ip or None,
        'is_agente': data.get('is_agente') in (True, 1, '1', 'on', 'true', 'sim'),
        'em_estoque': data.get('em_estoque') in (True, 1, '1', 'on', 'true', 'sim'),
        'prazo_execucao_horas': normalizar_prazo_execucao(
            data.get('prazo_execucao_horas') or data.get('prazo_execucao')
        ),
        'atualizado_em': datetime.utcnow(),
    }


@main.route('/api/equipamentos', methods=['GET', 'POST'])
@login_required
def api_equipamentos():
    if request.method == 'GET':
        codigo = (request.args.get('codigo') or request.args.get('patrimonio') or '').strip()
        if codigo:
            eq = (
                Equipamento.query.options(joinedload(Equipamento.cliente))
                .filter(Equipamento.patrimonio == codigo)
                .first()
            )
            return jsonify({'ok': True, 'equipamento': eq.to_dict() if eq else None})
        cliente_id = request.args.get('cliente_id', type=int)
        q = Equipamento.query.options(joinedload(Equipamento.cliente))
        if cliente_id:
            q = q.filter_by(cliente_id=cliente_id)
        itens = q.order_by(Equipamento.patrimonio.asc()).all()
        return jsonify({'ok': True, 'equipamentos': [e.to_dict() for e in itens]})
    data = request.get_json(silent=True) or request.form
    try:
        campos = _dados_equipamento_form(data)
        equipamento = Equipamento(**campos)
        db.session.add(equipamento)
        db.session.commit()
        return jsonify({
            'ok': True,
            'success': True,
            'message': 'Equipamento cadastrado com sucesso!',
            'equipamento': equipamento.to_dict(),
        })
    except ValueError as exc:
        return jsonify({'ok': False, 'error': str(exc), 'message': str(exc)}), 400
    except IntegrityError:
        db.session.rollback()
        return jsonify({
            'ok': False,
            'error': 'Já existe um equipamento com este código.',
            'message': 'Já existe um equipamento com este código.',
        }), 400
    except Exception as exc:
        db.session.rollback()
        return jsonify({'ok': False, 'error': str(exc), 'message': str(exc)}), 400


@main.route('/api/equipamentos/<int:id>', methods=['GET', 'PUT', 'DELETE'])
@login_required
def api_equipamento(id):
    equipamento = Equipamento.query.get_or_404(id)
    if request.method == 'GET':
        return jsonify({'ok': True, 'equipamento': equipamento.to_dict()})
    if request.method == 'DELETE':
        try:
            Chamado.query.filter_by(equipamento_id=equipamento.id).update(
                {Chamado.equipamento_id: None}, synchronize_session=False
            )
            EquipamentoPreventiva.query.filter_by(equipamento_id=equipamento.id).delete(
                synchronize_session=False
            )
            EquipamentoTermo.query.filter_by(equipamento_id=equipamento.id).delete(
                synchronize_session=False
            )
            db.session.delete(equipamento)
            db.session.commit()
            return jsonify({'ok': True, 'success': True, 'message': 'Equipamento excluído.'})
        except Exception as exc:
            db.session.rollback()
            return jsonify({'ok': False, 'error': str(exc), 'message': str(exc)}), 400
    data = request.get_json(silent=True) or request.form
    try:
        campos = _dados_equipamento_form(data)
        equipamento.patrimonio = campos['patrimonio']
        equipamento.nome_equipamento = campos['nome_equipamento']
        equipamento.marca = campos['marca']
        equipamento.modelo = campos['modelo']
        equipamento.numero_serie = campos.get('numero_serie')
        equipamento.setor = campos['setor']
        equipamento.localizacao = campos['localizacao']
        equipamento.local = campos['local']
        equipamento.data_compra = campos['data_compra']
        equipamento.cliente_id = campos['cliente_id']
        equipamento.tipo_equipamento = campos['tipo_equipamento']
        equipamento.prazo_execucao_horas = campos['prazo_execucao_horas']
        db.session.commit()
        return jsonify({
            'ok': True,
            'success': True,
            'message': 'Equipamento atualizado com sucesso!',
            'equipamento': equipamento.to_dict(),
        })
    except ValueError as exc:
        return jsonify({'ok': False, 'error': str(exc), 'message': str(exc)}), 400
    except IntegrityError:
        db.session.rollback()
        return jsonify({
            'ok': False,
            'error': 'Já existe um equipamento com este código.',
            'message': 'Já existe um equipamento com este código.',
        }), 400
    except Exception as exc:
        db.session.rollback()
        return jsonify({'ok': False, 'error': str(exc), 'message': str(exc)}), 400



def _eq_user():
    return Usuario.query.get(session['user_id'])


def _link_termo(token):
    return url_for('main.assinar_termo_publico', token=token, _external=True)


@main.route('/api/equipamentos/cronograma')
@login_required
def api_equipamentos_cronograma():
    from equipamento_service import ocorrencias_preventiva
    ano = request.args.get('ano', type=int) or date.today().year
    itens = (
        EquipamentoPreventiva.query.options(
            joinedload(EquipamentoPreventiva.equipamento).joinedload(Equipamento.cliente)
        )
        .filter_by(ativa=True)
        .all()
    )
    cores = [
        '#7c3aed', '#dc2626', '#eab308', '#16a34a', '#0f766e', '#2563eb',
        '#db2777', '#ea580c', '#4f46e5', '#0891b2',
    ]
    out = []
    for i, prev in enumerate(itens):
        eq = prev.equipamento
        if not eq:
            continue
        dias = [d.isoformat() for d in ocorrencias_preventiva(prev, ano=ano)]
        out.append({
            'id': eq.id,
            'nome': eq.nome_equipamento,
            'codigo': eq.patrimonio or '',
            'cor': cores[i % len(cores)],
            'frequencia': prev.frequencia,
            'dias': dias,
        })
    return jsonify({'ok': True, 'ano': ano, 'itens': out})


@main.route('/api/equipamentos/<int:id>/preventiva', methods=['GET', 'POST'])
@login_required
def api_equipamento_preventiva(id):
    from equipamento_service import salvar_preventiva
    eq = Equipamento.query.get_or_404(id)
    if request.method == 'GET':
        return jsonify({'ok': True, 'equipamento': eq.to_dict()})
    data = request.get_json(silent=True) or request.form
    try:
        _prev, chamado = salvar_preventiva(eq, data, _eq_user())
        payload = {
            'ok': True,
            'equipamento': eq.to_dict(),
            'chamado_id': chamado.id if chamado else None,
            'chamado_numero': chamado.numero_chamado if chamado else None,
        }
        if chamado:
            payload['message'] = (
                f'Preventiva gravada. Chamado {chamado.numero_chamado} aberto automaticamente.'
            )
        else:
            payload['message'] = 'Preventiva gravada.'
        return jsonify(payload)
    except ValueError as extra:
        return jsonify({'ok': False, 'error': str(extra)}), 400
    except Exception as extra:
        db.session.rollback()
        return jsonify({'ok': False, 'error': str(extra)}), 400


@main.route('/api/equipamentos/<int:id>/termo', methods=['GET'])
@login_required
def api_equipamento_termo(id):
    from equipamento_service import termo_para_api
    eq = Equipamento.query.get_or_404(id)
    termo = eq.termo_atual()
    link = _link_termo(termo.token) if termo and termo.token else None
    return jsonify({
        'ok': True,
        'equipamento': eq.to_dict(),
        'termo': termo_para_api(termo, link=link),
        'sugeridos': acessorios_sugeridos(eq.tipo_equipamento_norm()),
    })


@main.route('/api/equipamentos/<int:id>/termo/salvar', methods=['POST'])
@login_required
def api_equipamento_termo_salvar(id):
    from equipamento_service import salvar_termo, termo_para_api
    eq = Equipamento.query.get_or_404(id)
    data = request.get_json(silent=True) or request.form
    try:
        termo = salvar_termo(eq, data, _eq_user())
        link = _link_termo(termo.token) if termo and termo.token else None
        return jsonify({
            'ok': True,
            'message': 'Termo salvo.',
            'link': link,
            'termo': termo_para_api(termo, link=link),
            'equipamento': eq.to_dict(),
        })
    except ValueError as extra:
        return jsonify({'ok': False, 'error': str(extra)}), 400
    except Exception as extra:
        db.session.rollback()
        return jsonify({'ok': False, 'error': str(extra)}), 400


@main.route('/api/equipamentos/<int:id>/termo/enviar', methods=['POST'])
@login_required
def api_equipamento_termo_enviar(id):
    from equipamento_service import criar_ou_reenviar_termo, termo_para_api
    eq = Equipamento.query.get_or_404(id)
    data = request.get_json(silent=True) or request.form
    try:
        termo, link, canais, erros = criar_ou_reenviar_termo(
            eq, data, _eq_user(), _link_termo
        )
        msg = 'Link gerado.'
        if 'email' in canais:
            msg = 'Link enviado por e-mail.'
        elif 'whatsapp' in canais:
            msg = 'Link enviado por WhatsApp.'
        if erros:
            msg = (msg + ' ' + ' '.join(erros)).strip()
        return jsonify({
            'ok': True,
            'message': msg,
            'link': link,
            'canais': canais,
            'erros': erros,
            'termo': termo_para_api(termo, link=link),
            'equipamento': eq.to_dict(),
        })
    except ValueError as extra:
        return jsonify({'ok': False, 'error': str(extra)}), 400
    except Exception as extra:
        db.session.rollback()
        return jsonify({'ok': False, 'error': str(extra)}), 400


@main.route('/equipamentos/<int:id>/termo/imprimir')
@login_required
def imprimir_termo_equipamento(id):
    eq = Equipamento.query.get_or_404(id)
    termo = eq.termo_atual()
    if not termo or termo.status != 'assinado':
        flash('Este equipamento ainda não tem termo assinado.', 'error')
        return redirect(url_for('main.listar_equipamentos'))
    return render_template(
        'termo_responsabilidade.html',
        termo=termo,
        equipamento=eq,
        modo='imprimir',
        publico=False,
    )


@main.route('/termo/<token>', methods=['GET', 'POST'])
def assinar_termo_publico(token):
    from equipamento_service import assinar_termo
    termo = EquipamentoTermo.query.filter_by(token=token).first()
    if not termo:
        return render_template(
            'termo_responsabilidade.html', termo=None, modo='invalido', publico=True
        ), 404
    eq = termo.equipamento
    if request.method == 'POST':
        data = request.get_json(silent=True) or request.form
        try:
            assinar_termo(termo, data)
            if _wants_json() or request.is_json:
                return jsonify({'ok': True, 'message': 'Termo assinado com sucesso.'})
            return redirect(url_for('main.assinar_termo_publico', token=token))
        except ValueError as extra:
            if _wants_json() or request.is_json:
                return jsonify({'ok': False, 'error': str(extra)}), 400
            flash(str(extra), 'error')
    return render_template(
        'termo_responsabilidade.html',
        termo=termo,
        equipamento=eq,
        modo='ver' if termo.status == 'assinado' else 'assinar',
        publico=True,
    )


@main.route('/novo_equipamento', methods=['GET', 'POST'])
@login_required
def novo_equipamento():
    """Criar novo equipamento (popup na listagem; POST legado ainda aceito)."""
    if request.method == 'GET':
        return redirect(url_for('main.listar_equipamentos'))
    clientes = _clientes_para_chamados()
    try:
        campos = _dados_equipamento_form(request.form)
        equipamento = Equipamento(**campos)
        db.session.add(equipamento)
        db.session.commit()
        flash('Equipamento criado com sucesso!', 'success')
        return redirect(url_for('main.listar_equipamentos'))
    except Exception as e:
        db.session.rollback()
        flash(f'Erro ao criar equipamento: {str(e)}', 'error')
    setores = ChamadoSetor.query.order_by(ChamadoSetor.nome).all()
    return render_template(
        'equipamentos.html',
        equipamentos=Equipamento.query.all(),
        clientes=clientes,
        setores=setores,
    )


@main.route('/equipamentos/<int:id>/editar', methods=['GET', 'POST'])
@login_required
def editar_equipamento(id):
    """Editar equipamento existente (popup na listagem)."""
    if request.method == 'GET':
        return redirect(url_for('main.listar_equipamentos'))
    equipamento = Equipamento.query.get_or_404(id)
    try:
        campos = _dados_equipamento_form(request.form)
        equipamento.patrimonio = campos['patrimonio']
        equipamento.nome_equipamento = campos['nome_equipamento']
        equipamento.marca = campos['marca']
        equipamento.modelo = campos['modelo']
        equipamento.numero_serie = campos.get('numero_serie')
        equipamento.setor = campos['setor']
        equipamento.localizacao = campos['localizacao']
        equipamento.local = campos['local']
        equipamento.data_compra = campos['data_compra']
        equipamento.cliente_id = campos['cliente_id']
        equipamento.tipo_equipamento = campos['tipo_equipamento']
        equipamento.prazo_execucao_horas = campos['prazo_execucao_horas']
        db.session.commit()
        flash('Equipamento atualizado com sucesso!', 'success')
        return redirect(url_for('main.listar_equipamentos'))
    except Exception as e:
        flash(f'Erro ao atualizar equipamento: {str(e)}', 'error')
        db.session.rollback()
    return redirect(url_for('main.listar_equipamentos'))


@main.route('/chamados/auditoria')
@login_required
def auditoria():
    """Auditoria dentro do layout de Gestão de Chamados (sidebar preservada)."""
    from datetime import date, timedelta
    from audit_service import listar_logs, ensure_audit_table
    from nutricao_service import _parse_date

    ensure_audit_table()
    hoje = date.today()
    data_de = _parse_date(request.args.get('data_de')) or (hoje - timedelta(days=7))
    data_ate = _parse_date(request.args.get('data_ate')) or hoje
    # Sem parâmetro: filtra chamados; modulo='' (Todos) vem do form como string vazia
    if 'modulo' in request.args:
        modulo = (request.args.get('modulo') or '').strip() or None
    else:
        modulo = 'chamados'
    usuario = (request.args.get('usuario') or '').strip() or None
    acao = (request.args.get('acao') or '').strip() or None
    q = (request.args.get('q') or '').strip() or None
    try:
        limit = min(int(request.args.get('limit') or 200), 500)
    except (TypeError, ValueError):
        limit = 200

    total, logs = listar_logs(
        modulo=modulo,
        usuario=usuario,
        acao=acao,
        q=q,
        data_de=data_de,
        data_ate=data_ate,
        limit=limit,
        offset=0,
    )
    return render_template(
        'auditoria.html',
        logs=logs,
        total=total,
        filtros={
            'data_de': data_de.isoformat(),
            'data_ate': data_ate.isoformat(),
            'modulo': modulo or '',
            'usuario': usuario or '',
            'acao': acao or '',
            'q': q or '',
            'limit': limit,
        },
    )


def _filtro_periodo_chamados():
    """Filtro de data_criacao: presets 30/90/ano ou intervalo custom. Default: todos."""
    periodo = (request.args.get('periodo') or 'todos').strip().lower()
    if periodo not in ('todos', '30', '90', 'ano', 'custom'):
        periodo = 'todos'
    hoje = date.today()
    data_de = _parse_data_compra(request.args.get('data_de'))
    data_ate = _parse_data_compra(request.args.get('data_ate'))
    if periodo == '30':
        data_de, data_ate = hoje - timedelta(days=29), hoje
    elif periodo == '90':
        data_de, data_ate = hoje - timedelta(days=89), hoje
    elif periodo == 'ano':
        data_de, data_ate = date(hoje.year, 1, 1), hoje
    elif periodo == 'todos':
        data_de, data_ate = None, None
    else:
        periodo = 'custom'
        if data_de and data_ate and data_de > data_ate:
            data_de, data_ate = data_ate, data_de
    filtros = []
    if data_de:
        filtros.append(Chamado.data_criacao >= datetime.combine(data_de, datetime.min.time()))
    if data_ate:
        filtros.append(
            Chamado.data_criacao < datetime.combine(data_ate + timedelta(days=1), datetime.min.time())
        )
    return periodo, data_de, data_ate, filtros


@main.route('/relatorios')
@login_required
def relatorios():
    """Catálogo accordion de relatórios (estilo Tiflux)."""
    return render_template('relatorios.html', catalogo=RELATORIOS_CATALOGO)


def _pagina_relatorio_gestao():
    periodo, data_de, data_ate, filtros = _filtro_periodo_chamados()
    total_chamados = Chamado.query.filter(*filtros).count()
    clientes_distintos = (
        db.session.query(func.count(func.distinct(Chamado.cliente_id))).filter(*filtros).scalar() or 0
    )
    status_rows = (
        db.session.query(Chamado.status, func.count(Chamado.id))
        .filter(*filtros)
        .group_by(Chamado.status)
        .all()
    )
    status_map = {(s or '').strip(): n for s, n in status_rows}
    top_clientes_rows = (
        db.session.query(Cliente.nome, func.count(Chamado.id).label('total'))
        .join(Chamado)
        .filter(*filtros)
        .group_by(Cliente.id, Cliente.nome)
        .order_by(func.count(Chamado.id).desc())
        .limit(10)
        .all()
    )
    top_clientes = []
    for nome, total in top_clientes_rows:
        pct = round((total * 100.0 / total_chamados), 1) if total_chamados else 0
        top_clientes.append({'nome': nome or '—', 'total': int(total), 'pct': pct})
    top = top_clientes[0] if top_clientes else None
    stats = {
        'total': total_chamados,
        'clientes': int(clientes_distintos),
        'top_cliente': top['nome'] if top else '—',
        'top_cliente_qtd': top['total'] if top else 0,
        'pendentes': int(status_map.get('Pendente', 0)),
        'em_andamento': int(status_map.get('Em Andamento', 0)),
        'concluidos': int(sum(status_map.get(s, 0) for s in STATUS_FECHADOS)),
    }
    top_eq_rows = (
        db.session.query(Chamado.equipamento, func.count(Chamado.id).label('total'))
        .filter(Chamado.equipamento.isnot(None), Chamado.equipamento != '', *filtros)
        .group_by(Chamado.equipamento)
        .order_by(func.count(Chamado.id).desc())
        .limit(10)
        .all()
    )
    top_equipamentos = []
    for nome, total in top_eq_rows:
        pct = round((total * 100.0 / total_chamados), 1) if total_chamados else 0
        top_equipamentos.append({'nome': nome, 'total': int(total), 'pct': pct})
    equipamentos_problemas = {}
    for eq in top_equipamentos:
        tipos = (
            db.session.query(Chamado.tipo_servico, func.count(Chamado.id))
            .filter(Chamado.equipamento == eq['nome'], *filtros)
            .group_by(Chamado.tipo_servico)
            .order_by(func.count(Chamado.id).desc())
            .all()
        )
        equipamentos_problemas[eq['nome']] = [
            {'tipo': t or '—', 'total': int(n)} for t, n in tipos
        ]
    return render_template(
        'relatorios_gestao.html',
        stats=stats,
        top_clientes=top_clientes,
        top_equipamentos=top_equipamentos,
        equipamentos_problemas=equipamentos_problemas,
        filtros={
            'periodo': periodo,
            'data_de': data_de.isoformat() if data_de else '',
            'data_ate': data_ate.isoformat() if data_ate else '',
        },
    )


@main.route('/relatorios/gestao-indicadores')
@login_required
def relatorio_gestao():
    """Relatório gerencial com dados reais de chamados."""
    return _pagina_relatorio_gestao()


@main.route('/relatorios/<slug>')
@login_required
def relatorio_item(slug):
    if slug == 'gestao-indicadores':
        return _pagina_relatorio_gestao()
    if slug in ('carga-trabalho', 'executivo-atendentes', 'executivo', 'eficiencia-atendimento'):
        return _pagina_relatorio_atendentes(slug)
    titulo = slug.replace('-', ' ').title()
    for cat in RELATORIOS_CATALOGO:
        for item in cat['items']:
            if item['slug'] == slug:
                titulo = item['label']
                break
    return render_template(
        'relatorios_vazio.html',
        titulo=titulo,
        mensagem='Sem dados para este relatório.',
    )


def _pagina_relatorio_atendentes(slug):
    periodo, data_de, data_ate, filtros = _filtro_periodo_chamados()
    chamados = Chamado.query.options(
        joinedload(Chamado.mesa),
        joinedload(Chamado.contrato),
    ).filter(*filtros).all()
    titulos = {
        'carga-trabalho': 'Carga de trabalho',
        'executivo-atendentes': 'Executivo de atendentes',
        'executivo': 'Executivo',
        'eficiencia-atendimento': 'Eficiência de atendimento',
    }
    agrup = 'setor' if slug == 'executivo' else 'usuario'
    buckets = {}
    tempos = []
    sla_ok = sla_nok = 0
    agora = datetime.utcnow()
    for c in chamados:
        user = Usuario.query.get(c.tecnico_id) if c.tecnico_id else None
        if agrup == 'setor':
            key = (c.mesa.nome if c.mesa else None) or (user.setor if user else None) or (c.setor_destino or 'Sem área')
            nome = key
            setor = key
        else:
            key = c.tecnico_id or 0
            nome = user.nome if user else '—'
            setor = (user.setor if user else '') or (c.mesa.nome if c.mesa else '') or '—'
        row = buckets.setdefault(key, {
            'nome': nome, 'setor': setor, 'pendente': 0, 'andamento': 0,
            'concluidos': 0, 'total': 0, 'sla_ok': 0, 'sla_nok': 0, 'tempos': [],
        })
        row['total'] += 1
        st = (c.status or '').strip()
        if st == 'Pendente':
            row['pendente'] += 1
        elif status_fechado(st):
            row['concluidos'] += 1
        else:
            row['andamento'] += 1
        info = sla_do_chamado(c)
        if c.data_conclusao and c.data_criacao:
            horas = (c.data_conclusao - c.data_criacao).total_seconds() / 3600.0
            row['tempos'].append(horas)
            tempos.append(horas)
        if info and c.data_conclusao:
            ok = c.data_conclusao <= info['venc_solucao']
            if ok:
                row['sla_ok'] += 1
                sla_ok += 1
            else:
                row['sla_nok'] += 1
                sla_nok += 1
        elif info and not status_fechado(st) and info.get('solucao_vencida'):
            row['sla_nok'] += 1
            sla_nok += 1
    linhas = []
    for row in buckets.values():
        n_t = len(row['tempos'])
        media = round(sum(row['tempos']) / n_t, 1) if n_t else None
        aval = row['sla_ok'] + row['sla_nok']
        pct = round(row['sla_ok'] * 100.0 / aval, 1) if aval else None
        linhas.append({
            'nome': row['nome'],
            'setor': row['setor'],
            'pendente': row['pendente'],
            'andamento': row['andamento'],
            'concluidos': row['concluidos'],
            'total': row['total'],
            'tempo_medio': media,
            'sla_pct': pct,
        })
    linhas.sort(key=lambda r: r['total'], reverse=True)
    aval_total = sla_ok + sla_nok
    stats = {
        'volume': len(chamados),
        'tempo_medio': round(sum(tempos) / len(tempos), 1) if tempos else None,
        'sla_pct': round(sla_ok * 100.0 / aval_total, 1) if aval_total else None,
        'abertos': sum(1 for c in chamados if not status_fechado(c.status)),
        'concluidos': sum(1 for c in chamados if status_fechado(c.status)),
        'atendentes': len(linhas),
    }
    return render_template(
        'relatorios_atendentes.html',
        titulo=titulos.get(slug, 'Indicadores'),
        slug=slug,
        agrup=agrup,
        stats=stats,
        linhas=linhas,
        filtros={
            'periodo': periodo,
            'data_de': data_de.isoformat() if data_de else '',
            'data_ate': data_ate.isoformat() if data_ate else '',
        },
    )


def _parse_data_iso(valor):
    raw = (valor or '').strip()
    if not raw:
        return None
    for fmt in ('%Y-%m-%d', '%d/%m/%Y'):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def _gravar_contrato(form, row=None):
    cliente_id = form.get('cliente_id')
    if not str(cliente_id or '').isdigit():
        raise ValueError('Selecione um cliente.')
    cliente_id = int(cliente_id)
    if not Cliente.query.get(cliente_id):
        raise ValueError('Cliente inválido.')
    tipo = (form.get('tipo') or 'Suporte').strip()
    if tipo not in TIPOS_CONTRATO:
        tipo = 'Personalizado'
    padrao = sla_horas_tipo_contrato(tipo)
    at_h = form.get('sla_atendimento_horas')
    sol_h = form.get('sla_solucao_horas')
    at_h = int(at_h) if str(at_h or '').strip().isdigit() else padrao[0]
    sol_h = int(sol_h) if str(sol_h or '').strip().isdigit() else padrao[1]
    if row is None:
        row = Contrato(cliente_id=cliente_id)
        db.session.add(row)
    else:
        row.cliente_id = cliente_id
    row.tipo = tipo
    row.inicio = _parse_data_iso(form.get('inicio'))
    row.vencimento = _parse_data_iso(form.get('vencimento'))
    row.dados_faturamento = (form.get('dados_faturamento') or '').strip() or None
    row.valor = parse_valor_faturamento(form.get('valor'))
    row.observacao = (form.get('observacao') or '').strip() or None
    row.sla_atendimento_horas = at_h
    row.sla_solucao_horas = sol_h
    db.session.commit()
    return row


@main.route('/contratos', methods=['GET', 'POST'])
@login_required
def contratos():
    if request.method == 'POST':
        try:
            cid = request.form.get('id')
            row = Contrato.query.get(int(cid)) if str(cid or '').isdigit() else None
            _gravar_contrato(request.form, row)
            flash('Contrato salvo.', 'success')
        except Exception as e:
            db.session.rollback()
            flash(str(e), 'error')
        return redirect(url_for('main.contratos', cliente_id=request.form.get('cliente_id') or None))
    cliente_id = request.args.get('cliente_id', type=int)
    q = Contrato.query.options(joinedload(Contrato.cliente)).order_by(Contrato.id.desc())
    if cliente_id:
        q = q.filter_by(cliente_id=cliente_id)
    return render_template(
        'contratos.html',
        contratos=q.all(),
        clientes=Cliente.query.order_by(Cliente.nome.asc()).all(),
        tipos=TIPOS_CONTRATO,
        cliente_filtro=cliente_id,
        sla_tipos= {t: sla_horas_tipo_contrato(t) for t in TIPOS_CONTRATO},
    )


@main.route('/contratos/<int:id>/excluir', methods=['POST'])
@login_required
def excluir_contrato(id):
    row = Contrato.query.get_or_404(id)
    try:
        Chamado.query.filter_by(contrato_id=row.id).update({Chamado.contrato_id: None})
        db.session.delete(row)
        db.session.commit()
        flash('Contrato excluído.', 'success')
    except Exception as e:
        db.session.rollback()
        flash(str(e), 'error')
    return redirect(url_for('main.contratos'))


@main.route('/agenda')
@login_required
def agenda():
    user = Usuario.query.get(session['user_id'])
    visiveis = _query_chamados_usuario(user).all()
    eventos = []
    for c in visiveis:
        if not c.data_criacao or _chamado_e_preventiva(c):
            continue
        eventos.append({
            'id': c.id,
            'numero': c.numero_chamado,
            'titulo': _titulo_chamado(c),
            'data': c.data_criacao.strftime('%Y-%m-%d'),
            'hora': c.data_criacao.strftime('%H:%M'),
            'url': url_for('main.ver_chamado', id=c.id),
            'tipo': 'chamado',
        })
    try:
        from equipamento_service import chamado_preventiva_no_dia, ocorrencias_preventiva
        ano = date.today().year
        vistos = set()
        for prev in EquipamentoPreventiva.query.filter_by(ativa=True).all():
            eq = prev.equipamento
            if not eq:
                continue
            dias = list(ocorrencias_preventiva(prev, ano=ano))
            dias.extend(ocorrencias_preventiva(prev, ano=ano + 1))
            for dia in dias:
                chave = (eq.id, dia.isoformat())
                if chave in vistos:
                    continue
                vistos.add(chave)
                chamado = chamado_preventiva_no_dia(eq.id, dia)
                if chamado and (chamado.status or '') not in STATUS_FECHADOS:
                    eventos.append({
                        'id': chamado.id,
                        'numero': chamado.numero_chamado,
                        'titulo': _titulo_chamado(chamado),
                        'data': dia.strftime('%Y-%m-%d'),
                        'hora': '',
                        'url': url_for('main.ver_chamado', id=chamado.id),
                        'tipo': 'chamado',
                    })
                    continue
                nome = eq.nome_equipamento or 'Equipamento'
                eventos.append({
                    'id': 'prev-%s-%s' % (eq.id, dia.isoformat()),
                    'numero': 'Prev',
                    'titulo': 'Preventiva %s' % nome,
                    'data': dia.strftime('%Y-%m-%d'),
                    'hora': '',
                    'url': url_for('main.editar_equipamento', id=eq.id),
                    'tipo': 'preventiva',
                })
    except Exception:
        db.session.rollback()
    return render_template(
        'agenda.html',
        user_name=user.nome,
        eventos=eventos,
    )


def _texto_equipamento_chamado(chamado):
    """Nome, patrimônio e identificação do equipamento ligado ao chamado."""
    eq = getattr(chamado, 'equipamento_cadastro', None)
    if eq is None and getattr(chamado, 'equipamento_id', None):
        eq = Equipamento.query.get(chamado.equipamento_id)
    nome = patrimonio = marca = modelo = serie = local = ''
    eq_id = None
    if eq is not None:
        eq_id = eq.id
        nome = (eq.nome_equipamento or '').strip()
        patrimonio = (eq.patrimonio or '').strip()
        marca = (eq.marca or '').strip()
        modelo = (eq.modelo or '').strip()
        serie = (eq.numero_serie or '').strip()
        local = (eq.local or eq.localizacao or eq.setor or '').strip()
    if not nome:
        nome = (getattr(chamado, 'equipamento', None) or '').strip()
    if not patrimonio:
        patrimonio = (getattr(chamado, 'patrimonio', None) or '').strip()
    if not eq_id:
        eq_id = getattr(chamado, 'equipamento_id', None)
    return {
        'id': eq_id,
        'nome': nome,
        'patrimonio': patrimonio,
        'marca': marca,
        'modelo': modelo,
        'serie': serie,
        'local': local,
    }


def _juntar_limite(partes, limite, sep=', '):
    out = []
    for parte in partes:
        texto = (parte or '').strip()
        if not texto or texto in out:
            continue
        candidato = sep.join(out + [texto]) if out else texto
        if len(candidato) > limite:
            break
        out.append(texto)
    return sep.join(out)


def registrar_conhecimento_finalizacao(chamado, tecnico, o_que_foi_feito):
    """Leva a solução do chamado finalizado para a base de conhecimentos.

    Cada chamado gera um artigo. Se o técnico finalizar de novo, o mesmo
    artigo é atualizado. Uma falha aqui não desfaz a finalização.
    """
    feito = (o_que_foi_feito or '').strip()
    if not chamado or not getattr(chamado, 'id', None) or not feito:
        return None
    if not status_fechado(getattr(chamado, 'status', None)):
        return None
    usuario_id = getattr(tecnico, 'id', None) if tecnico is not None else None
    usuario_id = (
        usuario_id
        or getattr(chamado, 'atendente_id', None)
        or getattr(chamado, 'tecnico_id', None)
    )
    if not usuario_id:
        return None
    db.session.flush()
    try:
        with db.session.begin_nested():
            eq = _texto_equipamento_chamado(chamado)
            numero = (getattr(chamado, 'numero_chamado', None) or '').strip()
            cliente = ''
            if getattr(chamado, 'cliente', None):
                cliente = (chamado.cliente.nome or '').strip()
            tecnico_nome = (getattr(tecnico, 'nome', None) or '').strip() if tecnico else ''
            if not tecnico_nome and getattr(chamado, 'atendente', None):
                tecnico_nome = (chamado.atendente.nome or '').strip()
            if eq['nome']:
                base = eq['nome']
            elif eq['patrimonio']:
                base = 'Patrimônio %s' % eq['patrimonio']
            elif numero:
                base = 'Chamado %s' % numero
            else:
                base = 'Solução de chamado'
            titulo = base
            if numero and numero not in titulo:
                titulo = '%s — %s' % (titulo, numero)
            titulo = titulo[:200]
            marca_modelo = ' '.join(p for p in (eq['marca'], eq['modelo']) if p)
            rotulo = ' · '.join(p for p in (
                eq['nome'],
                ('Patrimônio %s' % eq['patrimonio']) if eq['patrimonio'] else '',
                marca_modelo,
                ('Série %s' % eq['serie']) if eq['serie'] else '',
            ) if p)[:200]
            tags = _juntar_limite([
                eq['nome'],
                eq['patrimonio'],
                eq['marca'],
                eq['modelo'],
                eq['serie'],
                cliente,
                numero,
            ], 255)
            problema = (getattr(chamado, 'descricao', None) or '').strip()
            corpo = (
                '<p><strong>Equipamento:</strong> %s</p>'
                '<p><strong>Marca / modelo:</strong> %s</p>'
                '<p><strong>Patrimônio:</strong> %s</p>'
                '<p><strong>Número de série:</strong> %s</p>'
                '<p><strong>Cliente:</strong> %s</p>'
                '<p><strong>Local:</strong> %s</p>'
                '<p><strong>Chamado:</strong> %s</p>'
                '<p><strong>Problema:</strong><br>%s</p>'
                '<p><strong>O que foi resolvido:</strong><br>%s</p>'
                '<p><strong>Técnico:</strong> %s</p>'
            ) % (
                _html_texto(eq['nome'] or '—'),
                _html_texto(marca_modelo or '—'),
                _html_texto(eq['patrimonio'] or '—'),
                _html_texto(eq['serie'] or '—'),
                _html_texto(cliente or '—'),
                _html_texto(eq['local'] or '—'),
                _html_texto(numero or '—'),
                _html_texto(problema or '—'),
                _html_texto(feito),
                _html_texto(tecnico_nome or '—'),
            )
            row = ChamadoConhecimento.query.filter_by(chamado_id=chamado.id).first()
            if row is None:
                row = ChamadoConhecimento(
                    titulo=titulo,
                    pasta=PASTA_CONHECIMENTO_PADRAO,
                    tags=tags,
                    catalogo='Equipamento',
                    corpo=corpo,
                    usuario_id=usuario_id,
                    chamado_id=chamado.id,
                    equipamento_id=eq['id'],
                    equipamento_rotulo=rotulo or None,
                )
                db.session.add(row)
            else:
                row.titulo = titulo
                row.tags = tags
                row.corpo = corpo
                row.equipamento_id = eq['id']
                row.equipamento_rotulo = rotulo or None
                if not (row.pasta or '').strip():
                    row.pasta = PASTA_CONHECIMENTO_PADRAO
            db.session.flush()
        return row
    except Exception as exc:
        print('Falha ao gravar conhecimento do chamado %s: %s' % (
            getattr(chamado, 'id', ''), exc,
        ))
        return None


def importar_solucoes_finalizadas():
    """Copia, uma única vez, chamados já finalizados para Conhecimentos.

    A marca fica em chamado_config. Excluir um artigo depois não o traz de volta.
    """
    from sqlalchemy import inspect
    from models import ChamadoConfig

    insp = inspect(db.engine)
    tables = set(insp.get_table_names())
    if not {'chamados', 'chamado_conhecimentos', 'chamado_config'} <= tables:
        return 0
    if 'chamado_id' not in {c['name'] for c in insp.get_columns('chamado_conhecimentos')}:
        return 0
    if 'conhecimentos_importados' not in {c['name'] for c in insp.get_columns('chamado_config')}:
        return 0
    cfg = ChamadoConfig.query.order_by(ChamadoConfig.id.asc()).first()
    if cfg is None or cfg.conhecimentos_importados:
        return 0
    existentes = {
        row[0]
        for row in db.session.query(ChamadoConhecimento.chamado_id).filter(
            ChamadoConhecimento.chamado_id.isnot(None)
        ).all()
    }
    chamados = (
        Chamado.query
        .options(
            joinedload(Chamado.cliente),
            joinedload(Chamado.equipamento_cadastro),
            joinedload(Chamado.atendente),
            joinedload(Chamado.tecnico),
        )
        .filter(Chamado.status.in_(STATUS_FECHADOS))
        .all()
    )
    falhou = False
    criados = 0
    for chamado in chamados:
        if chamado.id in existentes:
            continue
        feito = (chamado.atendimento_notas or '').strip()
        if not feito:
            ultimo = (
                ChamadoAtendimento.query
                .filter_by(chamado_id=chamado.id)
                .order_by(ChamadoAtendimento.id.desc())
                .first()
            )
            feito = (ultimo.o_que_foi_consertado or '').strip() if ultimo else ''
        if not feito:
            continue
        tecnico = chamado.atendente or chamado.tecnico
        artigo = registrar_conhecimento_finalizacao(chamado, tecnico, feito)
        if artigo is None:
            falhou = True
            continue
        existentes.add(chamado.id)
        criados += 1
    if not falhou:
        cfg.conhecimentos_importados = True
    db.session.commit()
    return criados


def _apagar_arquivo_conhecimento(artigo):
    rel = (getattr(artigo, 'arquivo', None) or '').replace('\\', '/').lstrip('/')
    if not rel.startswith('uploads/conhecimentos/'):
        return
    path = Path(__file__).resolve().parent / 'static' / rel
    try:
        if path.is_file():
            path.unlink()
    except OSError:
        pass


_UPLOAD_CONHECIMENTOS = Path(__file__).resolve().parent / 'static' / 'uploads' / 'conhecimentos'
_CONH_MAX_BYTES = 25 * 1024 * 1024
_CONH_EXTS = {'.pdf', '.doc', '.docx', '.xls', '.xlsx', '.png', '.jpg', '.jpeg', '.webp', '.gif', '.txt', '.zip'}


def _sanitize_html(raw):
    import re
    text = raw or ''
    text = re.sub(r'(?is)<script[^>]*>.*?</script>', '', text)
    text = re.sub(r'(?is)<iframe[^>]*>.*?</iframe>', '', text)
    text = re.sub(r'(?i)\son\w+\s*=', ' ', text)
    return text.strip()


@main.route('/conhecimentos')
@login_required
def conhecimentos():
    q = (request.args.get('q') or '').strip()
    ordem = (request.args.get('ordem') or 'az').strip()
    query = ChamadoConhecimento.query
    if q:
        like = f'%{q}%'
        query = query.filter(or_(
            ChamadoConhecimento.titulo.ilike(like),
            ChamadoConhecimento.tags.ilike(like),
            ChamadoConhecimento.corpo.ilike(like),
            ChamadoConhecimento.equipamento_rotulo.ilike(like),
        ))
    if ordem == 'za':
        query = query.order_by(ChamadoConhecimento.titulo.desc())
    elif ordem == 'novo':
        query = query.order_by(ChamadoConhecimento.data_criacao.desc())
    else:
        query = query.order_by(ChamadoConhecimento.titulo.asc())
    artigos = query.all()
    nomes_pasta = [p.nome for p in ConhecimentoPasta.query.order_by(ConhecimentoPasta.nome.asc()).all()]
    if PASTA_CONHECIMENTO_PADRAO not in nomes_pasta:
        nomes_pasta.insert(0, PASTA_CONHECIMENTO_PADRAO)
    grupos = []
    seen = set()
    by_pasta = {}
    for a in artigos:
        nome = (a.pasta or PASTA_CONHECIMENTO_PADRAO).strip() or PASTA_CONHECIMENTO_PADRAO
        by_pasta.setdefault(nome, []).append(a)
        seen.add(nome)
    for nome in nomes_pasta:
        grupos.append({'nome': nome, 'artigos': by_pasta.get(nome, [])})
        seen.discard(nome)
    for nome in sorted(seen):
        grupos.append({'nome': nome, 'artigos': by_pasta.get(nome, [])})
    return render_template(
        'conhecimentos.html',
        artigos=artigos,
        grupos=grupos,
        q=q,
        ordem=ordem,
        pasta_filtro=request.args.get('pasta') or '',
    )


@main.route('/conhecimentos/novo', methods=['GET', 'POST'])
@login_required
def novo_conhecimento():
    if request.method == 'POST':
        titulo = (request.form.get('titulo') or '').strip()
        if not titulo:
            flash('Informe um título.', 'error')
            return render_template('conhecimento_form.html', pastas=_nomes_pastas())
        pasta = (request.form.get('pasta') or PASTA_CONHECIMENTO_PADRAO).strip() or PASTA_CONHECIMENTO_PADRAO
        nova = (request.form.get('pasta_nova') or '').strip()
        if nova:
            pasta = nova[:80]
            if not ConhecimentoPasta.query.filter_by(nome=pasta).first():
                db.session.add(ConhecimentoPasta(nome=pasta))
        tags = (request.form.get('tags') or '').strip()
        catalogo = (request.form.get('catalogo') or 'Todos').strip() or 'Todos'
        corpo = _sanitize_html(request.form.get('corpo'))
        arquivo_path = None
        arquivo_nome = None
        arq = request.files.get('arquivo')
        if arq and getattr(arq, 'filename', None):
            original = secure_filename(arq.filename)
            ext = Path(original).suffix.lower()
            if ext not in _CONH_EXTS:
                flash('Tipo de arquivo não permitido.', 'error')
                return render_template('conhecimento_form.html', pastas=_nomes_pastas())
            arq.seek(0, os.SEEK_END)
            size = arq.tell()
            arq.seek(0)
            if size > _CONH_MAX_BYTES:
                flash('Arquivo excede 25 MB.', 'error')
                return render_template('conhecimento_form.html', pastas=_nomes_pastas())
            _UPLOAD_CONHECIMENTOS.mkdir(parents=True, exist_ok=True)
            fname = f'c_{uuid.uuid4().hex[:12]}{ext}'
            dest = _UPLOAD_CONHECIMENTOS / fname
            arq.save(str(dest))
            arquivo_path = f'uploads/conhecimentos/{fname}'
            arquivo_nome = original
        row = ChamadoConhecimento(
            titulo=titulo[:200],
            pasta=pasta[:80],
            tags=tags[:255],
            catalogo=catalogo[:80],
            corpo=corpo,
            arquivo=arquivo_path,
            arquivo_nome=arquivo_nome,
            usuario_id=session['user_id'],
        )
        db.session.add(row)
        db.session.commit()
        flash('Conhecimento criado.', 'success')
        return redirect(url_for('main.conhecimentos'))
    return render_template('conhecimento_form.html', pastas=_nomes_pastas())


@main.route('/conhecimentos/<int:id>')
@login_required
def ver_conhecimento(id):
    artigo = ChamadoConhecimento.query.get_or_404(id)
    return render_template('conhecimento_ver.html', artigo=artigo)


@main.route('/conhecimentos/<int:id>/excluir', methods=['POST'])
@login_required
def excluir_conhecimento(id):
    artigo = ChamadoConhecimento.query.get_or_404(id)
    _apagar_arquivo_conhecimento(artigo)
    db.session.delete(artigo)
    db.session.commit()
    flash('Conhecimento excluído.', 'success')
    return redirect(url_for('main.conhecimentos'))


def _nomes_pastas():
    nomes = [p.nome for p in ConhecimentoPasta.query.order_by(ConhecimentoPasta.nome.asc()).all()]
    if PASTA_CONHECIMENTO_PADRAO not in nomes:
        nomes.insert(0, PASTA_CONHECIMENTO_PADRAO)
    return nomes


@main.route('/conhecimentos/pastas', methods=['POST'])
@login_required
def nova_pasta_conhecimento():
    nome = (request.form.get('nome') or '').strip()[:80]
    if not nome:
        flash('Informe o nome da pasta.', 'error')
        return redirect(url_for('main.conhecimentos'))
    if not ConhecimentoPasta.query.filter_by(nome=nome).first():
        db.session.add(ConhecimentoPasta(nome=nome))
        db.session.commit()
        flash('Pasta criada.', 'success')
    else:
        flash('Essa pasta já existe.', 'info')
    return redirect(url_for('main.conhecimentos'))


@main.route('/chamados/<int:id>/mensagem', methods=['POST'])
@login_required
def mensagem_chamado(id):
    user = Usuario.query.get(session['user_id'])
    chamado = Chamado.query.options(joinedload(Chamado.cliente)).get_or_404(id)
    texto = (request.form.get('texto') or '').strip()
    canal = (request.form.get('canal') or 'Chat').strip()
    if canal not in CANAIS_MENSAGEM:
        canal = 'Chat'
    interno = request.form.get('interno') in ('1', 'on', 'true', 'sim')
    if not texto:
        flash('Escreva a mensagem.', 'error')
        return redirect(url_for('main.ver_chamado', id=id, tab='com'))
    enviada = False
    if canal == 'E-mail' and not interno:
        dest = ((chamado.cliente.email if chamado.cliente else '') or '').strip()
        try:
            from email_service import smtp_configurado, enviar_email
            if dest and smtp_configurado():
                enviar_email(
                    dest,
                    f'Ticket {chamado.numero_chamado} — comunicação',
                    texto,
                )
                enviada = True
            elif canal == 'E-mail' and not dest:
                flash('Cliente sem e-mail; mensagem registrada sem envio.', 'info')
            elif not smtp_configurado():
                flash('SMTP não configurado; mensagem registrada sem envio.', 'info')
        except Exception as exc:
            flash(f'E-mail não enviado ({exc}). Mensagem registrada.', 'error')
    db.session.add(ChamadoMensagem(
        chamado_id=chamado.id,
        usuario_id=user.id if user else None,
        texto=texto,
        canal=canal if not interno else 'Interno',
        visivel_cliente=not interno,
        enviada=enviada,
        origem='usuario',
    ))
    db.session.commit()
    flash('Mensagem registrada.' + (' E-mail enviado.' if enviada else ''), 'success')
    return redirect(url_for('main.ver_chamado', id=id, tab='com'))


@main.route('/chamados/<int:id>/mesa', methods=['POST'])
@login_required
def atualizar_mesa_chamado(id):
    chamado = Chamado.query.get_or_404(id)
    mesa_id = resolver_mesa_id(request.form.get('mesa_id'))
    if mesa_id:
        chamado.mesa_id = mesa_id
        db.session.commit()
        flash('Mesa atualizada.', 'success')
    return redirect(url_for('main.ver_chamado', id=id))


@main.route('/automacoes', methods=['GET', 'POST'])
@login_required
def automacoes():
    if request.method == 'POST':
        acao = (request.form.get('acao') or 'regra').strip()
        try:
            if acao == 'mesa':
                nome = (request.form.get('nome') or '').strip()[:80]
                if not nome:
                    raise ValueError('Informe o nome da mesa.')
                if MesaServico.query.filter_by(nome=nome).first():
                    raise ValueError('Essa mesa já existe.')
                db.session.add(MesaServico(nome=nome, ativa=True))
                db.session.commit()
                flash('Mesa cadastrada.', 'success')
            elif acao == 'toggle_mesa':
                mesa = MesaServico.query.get_or_404(int(request.form['id']))
                mesa.ativa = not bool(mesa.ativa)
                db.session.commit()
            elif acao == 'sla':
                pri = normalizar_prioridade(request.form.get('prioridade'))
                at_h = int(request.form.get('prazo_atendimento_horas') or 8)
                sol_h = int(request.form.get('prazo_solucao_horas') or 24)
                row = SlaPrioridade.query.filter_by(prioridade=pri).first()
                if not row:
                    row = SlaPrioridade(prioridade=pri)
                    db.session.add(row)
                row.prazo_atendimento_horas = max(1, at_h)
                row.prazo_solucao_horas = max(1, sol_h)
                db.session.commit()
                flash('SLA atualizado.', 'success')
            elif acao == 'toggle_regra':
                regra = ChamadoAutomacao.query.get_or_404(int(request.form['id']))
                regra.ativa = not bool(regra.ativa)
                db.session.commit()
            elif acao == 'excluir_regra':
                regra = ChamadoAutomacao.query.get_or_404(int(request.form['id']))
                db.session.delete(regra)
                db.session.commit()
                flash('Automação excluída.', 'success')
            elif acao in ('regra', 'editar_regra'):
                nome = (request.form.get('nome') or '').strip()
                if not nome:
                    raise ValueError('Informe o nome da regra.')
                gatilho_val = (request.form.get('gatilho') or 'criar').strip()
                gatilhos_validos = ('criar', 'status', 'sla_proximo', 'sla_vencido', 'sem_resposta')
                dados = dict(
                    nome=nome[:120],
                    gatilho=gatilho_val if gatilho_val in gatilhos_validos else 'criar',
                    prioridade_quando=(request.form.get('prioridade_quando') or '').strip() or None,
                    status_quando=(request.form.get('status_quando') or '').strip() or None,
                    acao=(request.form.get('acao_regra') or 'mensagem').strip() or 'mensagem',
                    mensagem_padrao=(request.form.get('mensagem_padrao') or '').strip() or None,
                    mesa_id=int(request.form['mesa_id']) if str(request.form.get('mesa_id') or '').isdigit() else None,
                    ativa='ativa' in request.form,
                )
                if acao == 'editar_regra':
                    regra = ChamadoAutomacao.query.get_or_404(int(request.form['id']))
                    for k, v in dados.items():
                        setattr(regra, k, v)
                else:
                    dados['ativa'] = True
                    db.session.add(ChamadoAutomacao(**dados))
                db.session.commit()
                flash('Automação salva.', 'success')
        except Exception as e:
            db.session.rollback()
            flash(str(e), 'error')
        return redirect(url_for('main.automacoes'))
    return render_template(
        'automacoes.html',
        regras=ChamadoAutomacao.query.order_by(ChamadoAutomacao.id.asc()).all(),
        mesas=MesaServico.query.order_by(MesaServico.nome.asc()).all(),
        slas=SlaPrioridade.query.order_by(SlaPrioridade.id.asc()).all(),
        setores=listar_setores(TIPO_SETOR_CHAMADOS),
    )


@main.route('/api/equipamentos_por_cliente/<cliente_ref>', methods=['GET'])
@login_required
def equipamentos_por_cliente(cliente_ref):
    """Patrimônios vinculados ao cliente selecionado no chamado."""
    q = Equipamento.query
    if str(cliente_ref).isdigit():
        q = q.filter_by(cliente_id=int(cliente_ref))
    else:
        cli = Cliente.query.filter_by(nome=cliente_ref).first()
        if cli:
            q = q.filter_by(cliente_id=cli.id)
        else:
            q = q.filter(or_(Equipamento.localizacao == cliente_ref, Equipamento.setor == cliente_ref))
    equipamentos = q.order_by(Equipamento.patrimonio.asc(), Equipamento.nome_equipamento.asc()).all()
    return jsonify([
        {
            'id': e.id,
            'patrimonio': e.patrimonio or '',
            'nome_equipamento': e.nome_equipamento,
            'setor': e.setor or e.localizacao or '',
        }
        for e in equipamentos
    ])


@main.route('/chamados/whatsapp-mensagem')
@login_required
def whatsapp_mensagem():
    from whatsapp_chamados import (
        aviso_tecnico_ligado,
        config_ativa,
        mensagem_encaminhamento_tecnico_efetiva,
    )
    cfg = config_ativa()
    usuarios = WhatsAppChamadoUsuario.query.order_by(
        WhatsAppChamadoUsuario.atualizado_em.desc()
    ).all()
    return render_template(
        'whatsapp_mensagem.html',
        config=cfg,
        aviso_tecnico_ativo=aviso_tecnico_ligado(cfg),
        mensagem_tecnico=mensagem_encaminhamento_tecnico_efetiva(cfg),
        usuarios=[u.to_dict() for u in usuarios],
        clientes=[{'id': c.id, 'nome': c.nome} for c in _clientes_para_chamados()],
        setores=[{'id': s.id, 'nome': s.nome} for s in ChamadoSetor.query.filter_by(ativo=True).order_by(ChamadoSetor.nome).all()],
    )


@main.route('/api/chamados/whatsapp/status')
@login_required
def api_chamados_whatsapp_status():
    from whatsapp_pesagem import status_whatsapp
    from whatsapp_chamados import config_ativa
    data = status_whatsapp()
    if isinstance(data, dict):
        data.pop('qr', None)
        data['atendimento_ativo'] = bool(config_ativa().ativo)
    return jsonify(data)


@main.route('/api/chamados/whatsapp/config', methods=['POST'])
@login_required
def api_chamados_whatsapp_config():
    from whatsapp_chamados import (
        aviso_tecnico_ligado,
        config_ativa,
        mensagem_encaminhamento_tecnico_efetiva,
    )
    cfg = config_ativa()
    data = request.get_json(silent=True) or {}
    if 'ativo' in data:
        cfg.ativo = bool(data.get('ativo'))
    if 'aviso_tecnico_ativo' in data:
        cfg.aviso_tecnico_ativo = bool(data.get('aviso_tecnico_ativo'))
    if 'mensagem_encaminhamento_tecnico' in data:
        texto = (data.get('mensagem_encaminhamento_tecnico') or '').strip()
        if len(texto) > 2000:
            return jsonify({'ok': False, 'error': 'Mensagem muito longa (máximo 2000 caracteres).'}), 400
        cfg.mensagem_encaminhamento_tecnico = texto or None
    db.session.commit()
    return jsonify({
        'ok': True,
        'ativo': bool(cfg.ativo),
        'aviso_tecnico_ativo': aviso_tecnico_ligado(cfg),
        'mensagem_encaminhamento_tecnico': mensagem_encaminhamento_tecnico_efetiva(cfg),
    })


@main.route('/api/chamados/whatsapp/usuarios/<int:uid>', methods=['DELETE'])
@login_required
def api_chamados_whatsapp_usuario(uid):
    from models import WhatsAppChamadoLog
    row = WhatsAppChamadoUsuario.query.get_or_404(uid)
    WhatsAppChamadoLog.query.filter_by(usuario_id=row.id).delete(synchronize_session=False)
    db.session.delete(row)
    db.session.commit()
    return jsonify({'ok': True})


@main.route('/api/chamados/whatsapp/inbound', methods=['POST'])
def api_chamados_whatsapp_inbound():
    from whatsapp_pesagem import inbound_token, send_whatsapp
    from whatsapp_chamados import process_inbound
    expected = inbound_token()
    got = (request.headers.get('X-WA-Token') or '').strip()
    if not expected or got != expected:
        return jsonify({'ok': False, 'error': 'token inválido'}), 403
    payload = request.get_json(silent=True) or {}
    telefone = payload.get('from') or payload.get('telefone') or ''
    texto = payload.get('text') or payload.get('texto') or ''
    jid = payload.get('jid') or ''
    result = process_inbound(telefone, texto, sender=send_whatsapp, jid=jid)
    code = 200 if result.get('ok') else 400
    return jsonify(result), code


from acesso_remoto_routes import registrar_rotas_acesso_remoto
registrar_rotas_acesso_remoto(main, _CHAMADOS_ENDPOINT_MENUS)

from integracao_manutencao_routes import registrar_rotas_integracao
registrar_rotas_integracao(main, _CHAMADOS_ENDPOINT_MENUS)

