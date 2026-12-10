"""Tela de auditoria da integração com o MeuSGS e o aviso (webhook)."""
from flask import jsonify, redirect, render_template, request, session, url_for

from integracao_manutencao import (
    IntegracaoErro,
    IntegracaoManutencao,
    SITUACOES,
    apagar_registro,
    consultar_pendentes,
    consultar_registro,
    configuracao,
    enviar_encaminhamento,
    eventos_de,
    fotos_envio,
    fotos_retorno,
    listar_registros,
    receber_aviso,
    rotulo_situacao,
    texto_para_whatsapp,
)
from models import Usuario, fmt_brasilia


def _usuario():
    if 'user_id' not in session:
        return None
    return Usuario.query.get(session['user_id'])


def _url_aviso():
    cfg = configuracao()
    base = cfg['publica'] or (request.host_url or '').rstrip('/')
    return base.rstrip('/') + '/api/integracoes/manutencao/aviso'


def registrar_rotas_integracao(main, menu_map):
    @main.route('/integracao-api')
    def integracao_api_pagina():
        if not _usuario():
            return redirect(url_for('main.login'))
        busca = (request.args.get('q') or '').strip()
        situacao = (request.args.get('situacao') or '').strip()
        registros = listar_registros(busca, situacao)
        cfg = configuracao()
        linhas = []
        for row in registros:
            chamado = row.chamado
            linhas.append({
                'row': row,
                'situacao_rotulo': rotulo_situacao(row.situacao, row.envio_ok),
                'enviado_em': fmt_brasilia(row.enviado_em),
                'data_atendimento': fmt_brasilia(row.data_atendimento),
                'concluido_em': fmt_brasilia(row.concluido_em),
                'fotos_envio': fotos_envio(row),
                'fotos_retorno': fotos_retorno(row),
                'eventos': eventos_de(row),
                'telefone': ((chamado.contato_abertura if chamado else '') or '').strip(),
            })
        return render_template(
            'integracao_api.html',
            linhas=linhas,
            busca=busca,
            situacao=situacao,
            situacoes=SITUACOES,
            chave_ok=bool(cfg['chave']),
            segredo_ok=bool(cfg['segredo']),
            url_aviso=_url_aviso(),
        )

    @main.route('/integracao-api/consultar-pendentes', methods=['POST'])
    def integracao_api_consultar_pendentes():
        if not _usuario():
            return jsonify({'ok': False, 'message': 'Faça login para continuar.'}), 401
        try:
            resultado = consultar_pendentes()
        except IntegracaoErro as exc:
            return jsonify({'ok': False, 'message': str(exc)}), 400
        return jsonify({'ok': True, **resultado})

    @main.route('/integracao-api/<int:registro_id>/consultar', methods=['POST'])
    def integracao_api_consultar(registro_id):
        if not _usuario():
            return jsonify({'ok': False, 'message': 'Faça login para continuar.'}), 401
        row = IntegracaoManutencao.query.get_or_404(registro_id)
        try:
            consultar_registro(row)
        except IntegracaoErro as exc:
            return jsonify({'ok': False, 'message': str(exc)}), 400
        return jsonify({
            'ok': True,
            'situacao': row.situacao,
            'os_sgs': row.os_sgs,
            'executado_por': row.executado_por,
        })

    @main.route('/integracao-api/<int:registro_id>/reenviar', methods=['POST'])
    def integracao_api_reenviar(registro_id):
        if not _usuario():
            return jsonify({'ok': False, 'message': 'Faça login para continuar.'}), 401
        row = IntegracaoManutencao.query.get_or_404(registro_id)
        chamado = row.chamado
        if chamado is None:
            return jsonify({'ok': False, 'message': 'Chamado não encontrado.'}), 404
        usuario = _usuario()
        resultado = enviar_encaminhamento(chamado, usuario, origem='reenvio')
        codigo = 200 if resultado.get('ok') else 400
        return jsonify({
            'ok': bool(resultado.get('ok')),
            'message': 'Reenviado.' if resultado.get('ok') else (resultado.get('erro') or 'Falha no reenvio.'),
            'duplicado': bool(resultado.get('duplicado')),
        }), codigo

    @main.route('/integracao-api/<int:registro_id>/whatsapp', methods=['POST'])
    def integracao_api_whatsapp(registro_id):
        if not _usuario():
            return jsonify({'ok': False, 'message': 'Faça login para continuar.'}), 401
        row = IntegracaoManutencao.query.get_or_404(registro_id)
        corpo = request.get_json(silent=True) or {}
        telefone = (corpo.get('telefone') or request.form.get('telefone') or '').strip()
        if not telefone and row.chamado is not None:
            telefone = (row.chamado.contato_abertura or '').strip()
        from whatsapp_pesagem import send_whatsapp
        resultado = send_whatsapp(telefone, texto_para_whatsapp(row)) or {}
        if resultado.get('ok') is False or resultado.get('error'):
            return jsonify({
                'ok': False,
                'message': resultado.get('error') or 'Falha ao enviar no WhatsApp.',
            }), 400
        return jsonify({'ok': True, 'message': 'Enviado no WhatsApp.'})

    @main.route('/integracao-api/<int:registro_id>/apagar', methods=['POST'])
    def integracao_api_apagar(registro_id):
        if not _usuario():
            return jsonify({'ok': False, 'message': 'Faça login para continuar.'}), 401
        row = IntegracaoManutencao.query.get_or_404(registro_id)
        numero = row.numero_os
        apagar_registro(row)
        return jsonify({'ok': True, 'message': 'Envio %s apagado da tabela.' % numero})

    @main.route('/api/integracoes/manutencao/aviso', methods=['POST'])
    def integracao_manutencao_aviso():
        corpo = request.get_data() or b''
        try:
            receber_aviso(
                corpo,
                request.headers.get('X-SGS-Assinatura'),
                (request.headers.get('X-SGS-Evento') or '').strip() or None,
            )
        except IntegracaoErro as exc:
            codigo = 401 if 'assinatura' in str(exc) else 400
            return jsonify({'ok': False, 'erro': str(exc)}), codigo
        except LookupError:
            return jsonify({'ok': False, 'erro': 'chamado não encontrado'}), 404
        return jsonify({'ok': True})

    menu_map['main.integracao_api_pagina'] = 'integracao_api'
    menu_map['main.integracao_api_consultar_pendentes'] = 'integracao_api'
    menu_map['main.integracao_api_consultar'] = 'integracao_api'
    menu_map['main.integracao_api_reenviar'] = 'integracao_api'
    menu_map['main.integracao_api_whatsapp'] = 'integracao_api'
    menu_map['main.integracao_api_apagar'] = 'integracao_api'
