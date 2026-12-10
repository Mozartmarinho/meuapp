from flask import Flask, send_from_directory
from routes import main
from routes_nutricao import nutricao
from routes_pesagem import pesagem
from routes_acesso import acesso
from routes_logistica import logistica
from routes_audit import auditoria
from models import db, Usuario
from db_config import SQLALCHEMY_DATABASE_URI
import models_nutricao  # noqa: F401 — registra tabelas de nutrição
import models_pesagem  # noqa: F401 — registra tabelas de pesagem
import models_acesso  # noqa: F401 — registra tabelas de controle de acesso
import models_logistica  # noqa: F401 — registra tabelas de logística
import models_audit  # noqa: F401 — registra tabelas de auditoria
import os
import socket
import threading


def create_app():
    app = Flask(__name__)
    app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'saogeraldo2025')
    app.config['SQLALCHEMY_DATABASE_URI'] = SQLALCHEMY_DATABASE_URI
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    app.config['MAX_CONTENT_LENGTH'] = int(
        os.environ.get('MAX_CONTENT_LENGTH', 64 * 1024 * 1024)
    )
    # Dual HTTP/HTTPS: cookies must work on both (do not force Secure-only).
    app.config['SESSION_COOKIE_SECURE'] = False
    app.config['REMEMBER_COOKIE_SECURE'] = False
    app.config['TEMPLATES_AUTO_RELOAD'] = True
    app.jinja_env.auto_reload = True
    app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 0

    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db.init_app(app)
    app.register_blueprint(main)
    app.register_blueprint(nutricao)
    app.register_blueprint(pesagem)
    app.register_blueprint(acesso)
    app.register_blueprint(logistica)
    app.register_blueprint(auditoria)

    from audit_service import register_audit_hooks
    register_audit_hooks(app)

    with app.app_context():
        try:
            ensure_chamados_schema()
        except Exception as extra:
            print(f"Aviso ao ajustar schema de chamados: {extra}")
        try:
            ensure_equipamentos_schema()
        except Exception as extra:
            print(f"Aviso ao ajustar schema de equipamentos: {extra}")
        try:
            ensure_whatsapp_chamado_schema()
        except Exception as exc:
            print(f"Aviso ao ajustar schema WhatsApp chamado: {exc}")
        try:
            ensure_tecnicos_schema()
        except Exception as exc:
            print(f"Aviso ao ajustar schema de técnicos: {exc}")
        try:
            ensure_logistica_schema()
        except Exception as extra:
            print(f"Aviso ao ajustar schema de logística: {extra}")
        try:
            from backup_service import ensure_backup_schema
            ensure_backup_schema()
        except Exception as extra:
            print(f"Aviso ao ajustar schema de backup: {extra}")

    @app.context_processor
    def inject_acesso():
        from flask import session
        user = None
        if session.get('user_id'):
            user = Usuario.query.get(session['user_id'])
        nome = ''
        if user is not None:
            nome = str(
                getattr(user, 'nome', None)
                or getattr(user, 'email', None)
                or getattr(user, 'usuario', None)
                or ''
            ).strip()
        if not nome:
            nome = str(session.get('user_name') or session.get('user_email') or '').strip()
        return {
            'usuario_atual': user,
            'usuario_nome_sessao': nome,
            'usuario_sistema': _nome_usuario_sistema(),
        }

    @app.after_request
    def _html_no_store(response):
        ctype = response.headers.get('Content-Type', '')
        if 'text/html' in ctype:
            response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
            response.headers['Pragma'] = 'no-cache'
            response.headers['Expires'] = '0'
        return response

    @app.route('/nutricao/versao')
    def nutricao_versao():
        rev = _app_revision() or 'sem-git'
        pasta = os.path.dirname(os.path.abspath(__file__))
        corpo = f'meuapp {rev}\npasta {pasta}\n'
        return corpo, 200, {
            'Content-Type': 'text/plain; charset=utf-8',
            'Cache-Control': 'no-store, no-cache, must-revalidate, max-age=0',
        }

    @app.route('/favicon.ico')
    def favicon():
        return send_from_directory(
            os.path.join(app.root_path, 'static', 'img'),
            'favicon.ico',
            mimetype='image/vnd.microsoft.icon',
        )

    @app.before_request
    def _bloquear_acesso_desativado():
        from flask import flash, jsonify, redirect, request, session, url_for
        uid = session.get('user_id')
        if not uid or request.endpoint in ('main.login', 'main.logout', 'static', None):
            return None
        user = Usuario.query.get(uid)
        if user is not None and user.ativo:
            return None
        session.clear()
        wants_json = (
            request.headers.get('X-Requested-With') == 'XMLHttpRequest'
            or 'application/json' in (request.headers.get('Accept') or '')
            or '/api/' in (request.path or '')
        )
        if wants_json:
            return jsonify({'ok': False, 'message': 'Este acesso está desativado.'}), 401
        flash('Este acesso está desativado.', 'error')
        return redirect(url_for('main.login'))

    return app


_APP_REVISION_CACHE = None


def _nome_usuario_sistema():
    """Nome do usuário logado no Windows/sistema operacional."""
    for key in ('USERNAME', 'USER', 'LOGNAME'):
        nome = (os.environ.get(key) or '').strip()
        if nome:
            return nome
    try:
        import getpass
        return (getpass.getuser() or '').strip()
    except Exception:
        return ''


def _app_revision():
    """Short git SHA for /nutricao/versao and console startup."""
    global _APP_REVISION_CACHE
    if _APP_REVISION_CACHE is not None:
        return _APP_REVISION_CACHE
    try:
        import subprocess
        root = os.path.dirname(os.path.abspath(__file__))
        _APP_REVISION_CACHE = subprocess.check_output(
            ['git', 'rev-parse', '--short', 'HEAD'],
            cwd=root,
            stderr=subprocess.DEVNULL,
            timeout=2,
        ).decode('utf-8', 'replace').strip()
    except Exception:
        _APP_REVISION_CACHE = ''
    return _APP_REVISION_CACHE


def _port_available(host: str, port: int) -> bool:
    """Return True if we can bind host:port (then immediately release it)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def _resolve_https_port(host: str, preferred: int, fallback: int = 8443) -> int:
    if _port_available(host, preferred):
        return preferred
    if preferred != fallback and _port_available(host, fallback):
        print(
            f"AVISO: porta HTTPS {preferred} indisponível "
            f"(permissão de admin ou em uso). Usando {fallback}."
        )
        return fallback
    print(
        f"AVISO: não foi possível reservar HTTPS em {preferred} nem {fallback}; "
        f"tentando {preferred} mesmo assim."
    )
    return preferred


def run_http_and_https(app, host: str, http_port: int, https_port: int):
    """Serve HTTP on the main thread and HTTPS in a background thread."""
    from generate_certs import generate_self_signed_certs

    cert_file, key_file = generate_self_signed_certs()
    https_port = _resolve_https_port(host, https_port)

    def _serve_https():
        try:
            app.run(
                host=host,
                port=https_port,
                ssl_context=(cert_file, key_file),
                debug=False,
                use_reloader=False,
                threaded=True,
            )
        except OSError as exc:
            print(f"Falha ao iniciar HTTPS em {host}:{https_port}: {exc}")

    threading.Thread(target=_serve_https, name='flask-https', daemon=True).start()

    http_display = f"http://127.0.0.1:{http_port}/" if http_port != 80 else "http://127.0.0.1/"
    https_display = (
        f"https://127.0.0.1:{https_port}/" if https_port != 443 else "https://127.0.0.1/"
    )
    print(f"HTTP:  {http_display}  (bind {host}:{http_port})")
    print(f"HTTPS: {https_display}  (bind {host}:{https_port}, cert {cert_file})")
    print(
        "Nota: cert autoassinado. Sem trust no Windows, o Chrome/Edge avisa "
        "(rode trust_local_cert.ps1 ou: python generate_certs.py --trust; reinicie o navegador)."
    )

    # Reloader would spawn a second process and break the HTTPS thread.
    app.run(host=host, port=http_port, debug=True, use_reloader=False, threaded=True)


def ensure_usuarios_schema():
    """Garante colunas senha_hash, usuario e token em usuarios."""
    from sqlalchemy import inspect, text
    try:
        insp = inspect(db.engine)
        if 'usuarios' not in set(insp.get_table_names()):
            return
        cols = {c['name'] for c in insp.get_columns('usuarios')}
        if 'senha_hash' not in cols:
            if 'senha' in cols:
                db.session.execute(text('ALTER TABLE usuarios CHANGE COLUMN senha senha_hash VARCHAR(255) NOT NULL'))
            else:
                db.session.execute(text("ALTER TABLE usuarios ADD COLUMN senha_hash VARCHAR(255) NOT NULL DEFAULT ''"))
            db.session.commit()
            cols = {c['name'] for c in insp.get_columns('usuarios')}
        if 'usuario' not in cols:
            db.session.execute(text('ALTER TABLE usuarios ADD COLUMN usuario VARCHAR(80) NULL'))
            db.session.commit()
        if 'token' not in cols:
            db.session.execute(text('ALTER TABLE usuarios ADD COLUMN token VARCHAR(64) NULL'))
            db.session.commit()
        if 'reset_token' not in cols:
            db.session.execute(text('ALTER TABLE usuarios ADD COLUMN reset_token VARCHAR(80) NULL'))
            db.session.commit()
        if 'reset_token_expira' not in cols:
            db.session.execute(text('ALTER TABLE usuarios ADD COLUMN reset_token_expira DATETIME NULL'))
            db.session.commit()
        for col in ('is_master', 'perm_chamados', 'perm_nutricao', 'perm_pesagem', 'perm_logistica', 'perm_acesso', 'perm_portal'):
            if col not in cols:
                db.session.execute(text(f'ALTER TABLE usuarios ADD COLUMN {col} TINYINT(1) NOT NULL DEFAULT 0'))
                db.session.commit()
                cols.add(col)
                if col == 'perm_portal':
                    # herda quem já gerenciava acessos no legado
                    db.session.execute(text(
                        'UPDATE usuarios SET perm_portal = 1 '
                        'WHERE COALESCE(perm_acesso, 0) = 1 OR COALESCE(is_master, 0) = 1'
                    ))
                    db.session.commit()
        if 'setor' not in cols:
            db.session.execute(text('ALTER TABLE usuarios ADD COLUMN setor VARCHAR(80) NULL'))
            db.session.commit()
            cols.add('setor')
        if 'setor_nutricao' not in cols:
            db.session.execute(text('ALTER TABLE usuarios ADD COLUMN setor_nutricao VARCHAR(80) NULL'))
            db.session.commit()
            cols.add('setor_nutricao')
        if 'telefone' not in cols:
            db.session.execute(text('ALTER TABLE usuarios ADD COLUMN telefone VARCHAR(20) NULL'))
            db.session.commit()
            cols.add('telefone')
        if 'cliente_id' not in cols:
            db.session.execute(text('ALTER TABLE usuarios ADD COLUMN cliente_id INT NULL'))
            db.session.commit()
            cols.add('cliente_id')
        if 'cliente_todos' not in cols:
            db.session.execute(text(
                'ALTER TABLE usuarios ADD COLUMN cliente_todos TINYINT(1) NOT NULL DEFAULT 0'
            ))
            db.session.commit()
            cols.add('cliente_todos')
        if 'somente_nutricao_portal' not in cols:
            db.session.execute(text(
                'ALTER TABLE usuarios ADD COLUMN somente_nutricao_portal TINYINT(1) NOT NULL DEFAULT 0'
            ))
            db.session.commit()
            cols.add('somente_nutricao_portal')
        try:
            db.session.execute(text('ALTER TABLE usuarios MODIFY COLUMN setor VARCHAR(80) NULL'))
            db.session.commit()
        except Exception:
            db.session.rollback()
        # Índice único em usuario (ignora se já existir)
        try:
            db.session.execute(text('CREATE UNIQUE INDEX uq_usuarios_usuario ON usuarios (usuario)'))
            db.session.commit()
        except Exception:
            db.session.rollback()
        try:
            fks = insp.get_foreign_keys('usuarios')
            has_fk = any(
                'cliente_id' in (fk.get('constrained_columns') or [])
                and fk.get('referred_table') == 'clientes'
                for fk in fks
            )
            if not has_fk and 'cliente_id' in cols and 'clientes' in set(insp.get_table_names()):
                db.session.execute(text(
                    'ALTER TABLE usuarios '
                    'ADD CONSTRAINT fk_usuarios_cliente '
                    'FOREIGN KEY (cliente_id) REFERENCES clientes(id)'
                ))
                db.session.commit()
        except Exception:
            db.session.rollback()
    except Exception:
        db.session.rollback()


def ensure_chamados_schema():
    """Garante colunas do modelo Chamado (tecnico_id, equipamento, atendimento) e FK de tecnico."""
    from sqlalchemy import inspect, text
    try:
        insp = inspect(db.engine)
        tables = set(insp.get_table_names())
        if 'chamados' in tables and 'chamado_avaliacoes' not in tables:
            from models import ChamadoAvaliacao
            ChamadoAvaliacao.__table__.create(db.engine, checkfirst=True)
            tables.add('chamado_avaliacoes')
        if 'chamados' not in tables:
            return
        cols = {c['name'] for c in insp.get_columns('chamados')}
        if 'tecnico_id' not in cols:
            db.session.execute(text('ALTER TABLE chamados ADD COLUMN tecnico_id INT NULL'))
            db.session.commit()
            cols.add('tecnico_id')
        if 'equipamento' not in cols:
            db.session.execute(text('ALTER TABLE chamados ADD COLUMN equipamento VARCHAR(100) NULL'))
            db.session.commit()
            cols.add('equipamento')
        extras = {
            'atendimento_notas': 'TEXT NULL',
            'setor_destino': 'VARCHAR(40) NULL',
            'setor_origem': 'VARCHAR(40) NULL',
            'encaminhamento_instrucoes': 'TEXT NULL',
            'encaminhado_por_id': 'INT NULL',
            'encaminhado_em': 'DATETIME NULL',
            'patrimonio': 'VARCHAR(50) NULL',
            'equipamento_id': 'INT NULL',
            'mesa_id': 'INT NULL',
            'contrato_id': 'INT NULL',
            'atendente_id': 'INT NULL',
            'atendendo_em': 'DATETIME NULL',
            'retomar_toque_em': 'DATETIME NULL',
            'abertura_atendimento_id': 'INT NULL',
            'data_inicio_atendimento': 'DATETIME NULL',
            'data_reagendamento': 'DATE NULL',
            'canal_abertura': 'VARCHAR(20) NULL',
            'contato_abertura': 'VARCHAR(120) NULL',
            'atribuido_usuario_id': 'INT NULL',
            'prazo_execucao_horas': 'INT NULL',
        }
        for col, ddl in extras.items():
            if col not in cols:
                db.session.execute(text(f'ALTER TABLE chamados ADD COLUMN {col} {ddl}'))
                db.session.commit()
                cols.add(col)
        try:
            from models import migrar_mesa_suporte_para_informatica, preencher_inicio_atendimento_legado
            migrar_mesa_suporte_para_informatica()
            preencher_inicio_atendimento_legado()
        except Exception:
            db.session.rollback()
        try:
            db.session.execute(text('ALTER TABLE chamados MODIFY COLUMN status VARCHAR(40) NULL'))
            db.session.commit()
        except Exception:
            db.session.rollback()
        try:
            db.session.execute(text('ALTER TABLE chamados MODIFY COLUMN setor_destino VARCHAR(80) NULL'))
            db.session.commit()
        except Exception:
            db.session.rollback()
        try:
            db.session.execute(text('ALTER TABLE chamados MODIFY COLUMN setor_origem VARCHAR(80) NULL'))
            db.session.commit()
        except Exception:
            db.session.rollback()
        insp = inspect(db.engine)
        tables = set(insp.get_table_names())
        if 'chamado_fotos' in tables:
            foto_info = {c['name']: c for c in insp.get_columns('chamado_fotos')}
            if 'tipo' not in foto_info:
                db.session.execute(text(
                    "ALTER TABLE chamado_fotos ADD COLUMN tipo VARCHAR(20) NULL DEFAULT 'conserto'"
                ))
                db.session.commit()
            # Produção tem `filename` NOT NULL sem default (erro 1364 ao gravar a foto).
            # Bancos novos, criados só pelo modelo antigo, não têm a coluna.
            if 'filename' not in foto_info:
                db.session.execute(text(
                    'ALTER TABLE chamado_fotos ADD COLUMN filename VARCHAR(255) NULL'
                ))
                db.session.commit()
            elif db.engine.dialect.name == 'mysql' and foto_info['filename'].get('nullable') is False:
                tipo_sql = foto_info['filename']['type'].compile(dialect=db.engine.dialect)
                db.session.execute(text(
                    f'ALTER TABLE chamado_fotos MODIFY COLUMN filename {tipo_sql} NULL'
                ))
                db.session.commit()
        if 'chamado_conhecimentos' in tables:
            kcols = {c['name'] for c in insp.get_columns('chamado_conhecimentos')}
            extras_conh = {
                'chamado_id': 'INT NULL',
                'equipamento_id': 'INT NULL',
                'equipamento_rotulo': 'VARCHAR(200) NULL',
            }
            for col, ddl in extras_conh.items():
                if col not in kcols:
                    db.session.execute(text(
                        f'ALTER TABLE chamado_conhecimentos ADD COLUMN {col} {ddl}'
                    ))
                    db.session.commit()
            try:
                db.session.execute(text(
                    'CREATE INDEX ix_chamado_conhecimentos_chamado_id '
                    'ON chamado_conhecimentos (chamado_id)'
                ))
                db.session.commit()
            except Exception:
                db.session.rollback()
        if 'usuarios' not in tables:
            return
        insp = inspect(db.engine)
        fks = insp.get_foreign_keys('chamados')
        has_fk = any(
            'tecnico_id' in (fk.get('constrained_columns') or [])
            and fk.get('referred_table') == 'usuarios'
            for fk in fks
        )
        if not has_fk:
            db.session.execute(text(
                'ALTER TABLE chamados '
                'ADD CONSTRAINT fk_chamados_tecnico '
                'FOREIGN KEY (tecnico_id) REFERENCES usuarios(id)'
            ))
            db.session.commit()
    except Exception:
        db.session.rollback()


def _garantir_coluna_equipamento_legado():
    """A coluna legado `equipamento` é NOT NULL sem default.

    O cadastro grava só nome_equipamento. O trigger copia o nome antes do
    INSERT/UPDATE para o MySQL não recusar a linha (erro 1364).
    """
    from sqlalchemy import text
    if db.engine.dialect.name != 'mysql':
        return
    try:
        db.session.execute(text(
            'ALTER TABLE equipamentos MODIFY COLUMN equipamento VARCHAR(100) NULL'
        ))
        db.session.commit()
    except Exception:
        db.session.rollback()
    for nome in ('equipamentos_bi_legado', 'equipamentos_bu_legado'):
        try:
            db.session.execute(text(f'DROP TRIGGER IF EXISTS {nome}'))
            db.session.commit()
        except Exception:
            db.session.rollback()
    try:
        db.session.execute(text(
            'CREATE TRIGGER equipamentos_bi_legado BEFORE INSERT ON equipamentos '
            'FOR EACH ROW BEGIN '
            'IF NEW.equipamento IS NULL OR NEW.equipamento = \'\' THEN '
            'SET NEW.equipamento = IFNULL(NEW.nome_equipamento, \'\'); '
            'END IF; '
            'END'
        ))
        db.session.execute(text(
            'CREATE TRIGGER equipamentos_bu_legado BEFORE UPDATE ON equipamentos '
            'FOR EACH ROW BEGIN '
            'IF NEW.nome_equipamento IS NOT NULL AND NEW.nome_equipamento != \'\' THEN '
            'SET NEW.equipamento = NEW.nome_equipamento; '
            'END IF; '
            'END'
        ))
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        print(f'Aviso: trigger de equipamento legado não criado: {exc}')


def ensure_equipamentos_schema():
    """Garante tabela/colunas de equipamentos (patrimônio vinculado ao cliente)."""
    from sqlalchemy import inspect, text
    try:
        insp = inspect(db.engine)
        tables = set(insp.get_table_names())
        if 'recurso_grupos' not in tables:
            from models import RecursoGrupo
            RecursoGrupo.__table__.create(db.engine, checkfirst=True)
        if 'equipamentos' not in tables:
            return
        cols = {c['name'] for c in insp.get_columns('equipamentos')}
        extras = {
            'setor': 'VARCHAR(100) NULL',
            'cliente_id': 'INT NULL',
            'patrimonio': 'VARCHAR(50) NULL',
            'localizacao': 'VARCHAR(100) NULL',
            'local': 'VARCHAR(200) NULL',
            'data_compra': 'DATE NULL',
            'data_manutencao': 'DATE NULL',
            'data_criacao': 'DATETIME NULL',
            'ativo': 'TINYINT(1) NOT NULL DEFAULT 1',
            'equipamento': 'VARCHAR(100) NULL',
            'nome_equipamento': 'VARCHAR(100) NULL',
            'marca': 'VARCHAR(100) NULL',
            'modelo': 'VARCHAR(100) NULL',
            'numero_serie': 'VARCHAR(50) NULL',
            'tipo_recurso': "VARCHAR(40) NULL DEFAULT 'Estação'",
            'tipo_equipamento': "VARCHAR(20) NOT NULL DEFAULT 'ti'",
            'grupo_id': 'INT NULL',
            'usuario_equipamento': 'VARCHAR(120) NULL',
            'ip': 'VARCHAR(45) NULL',
            'is_agente': 'TINYINT(1) NOT NULL DEFAULT 0',
            'em_estoque': 'TINYINT(1) NOT NULL DEFAULT 0',
            'atualizado_em': 'DATETIME NULL',
            'prazo_execucao_horas': 'INT NULL',
        }
        for col, ddl in extras.items():
            if col not in cols:
                try:
                    db.session.execute(text(
                        f'ALTER TABLE equipamentos ADD COLUMN `{col}` {ddl}'
                    ))
                    db.session.commit()
                    cols.add(col)
                    if col == 'em_estoque':
                        db.session.execute(text(
                            "UPDATE equipamentos SET em_estoque = 1 "
                            "WHERE LOWER(TRIM(IFNULL(setor, ''))) = 'estoque'"
                        ))
                        db.session.commit()
                except Exception as exc:
                    db.session.rollback()
                    print(f'Aviso: não foi possível criar equipamentos.{col}: {exc}')
        if 'equipamento' in cols and 'nome_equipamento' in cols:
            try:
                db.session.execute(text(
                    'UPDATE equipamentos SET nome_equipamento = equipamento '
                    'WHERE (nome_equipamento IS NULL OR nome_equipamento = \'\') '
                    'AND equipamento IS NOT NULL AND equipamento != \'\''
                ))
                db.session.execute(text(
                    'UPDATE equipamentos SET equipamento = nome_equipamento '
                    'WHERE (equipamento IS NULL OR equipamento = \'\') '
                    'AND nome_equipamento IS NOT NULL AND nome_equipamento != \'\''
                ))
                db.session.commit()
            except Exception:
                db.session.rollback()
            _garantir_coluna_equipamento_legado()
        try:
            db.session.execute(text(
                'ALTER TABLE equipamentos ADD CONSTRAINT fk_equipamentos_grupo '
                'FOREIGN KEY (grupo_id) REFERENCES recurso_grupos(id)'
            ))
            db.session.commit()
        except Exception:
            db.session.rollback()
        if 'clientes' in tables:
            fks = insp.get_foreign_keys('equipamentos')
            has_fk = any(
                'cliente_id' in (fk.get('constrained_columns') or [])
                and fk.get('referred_table') == 'clientes'
                for fk in fks
            )
            if not has_fk and 'cliente_id' in cols:
                try:
                    db.session.execute(text(
                        'ALTER TABLE equipamentos '
                        'ADD CONSTRAINT fk_equipamentos_cliente '
                        'FOREIGN KEY (cliente_id) REFERENCES clientes(id)'
                    ))
                    db.session.commit()
                except Exception:
                    db.session.rollback()
        from models import EquipamentoPreventiva, EquipamentoTermo
        try:
            EquipamentoPreventiva.__table__.create(db.engine, checkfirst=True)
        except Exception as exc:
            print(f'Aviso: não foi possível criar equipamento_preventivas: {exc}')
        try:
            EquipamentoTermo.__table__.create(db.engine, checkfirst=True)
        except Exception as extra:
            print(f'Aviso: não foi possível criar equipamento_termos: {extra}')
        try:
            if 'equipamento_termos' in set(insp.get_table_names()):
                tcols = {c['name'] for c in insp.get_columns('equipamento_termos')}
                if 'eq_tipo' not in tcols:
                    db.session.execute(text(
                        "ALTER TABLE equipamento_termos ADD COLUMN eq_tipo VARCHAR(20) NULL DEFAULT 'ti'"
                    ))
                    db.session.commit()
        except Exception as extra:
            db.session.rollback()
            print(f'Aviso: não foi possível criar equipamento_termos.eq_tipo: {extra}')
        if 'chamados' in tables:
            chamado_cols = {c['name'] for c in insp.get_columns('chamados')}
            if 'equipamento_id' in chamado_cols:
                fks = insp.get_foreign_keys('chamados')
                has_eq_fk = any(
                    'equipamento_id' in (fk.get('constrained_columns') or [])
                    and fk.get('referred_table') == 'equipamentos'
                    for fk in fks
                )
                if not has_eq_fk:
                    try:
                        db.session.execute(text(
                            'ALTER TABLE chamados '
                            'ADD CONSTRAINT fk_chamados_equipamento '
                            'FOREIGN KEY (equipamento_id) REFERENCES equipamentos(id)'
                        ))
                        db.session.commit()
                    except Exception:
                        db.session.rollback()
    except Exception:
        db.session.rollback()


def ensure_clientes_schema():
    """Garante colunas do modelo Cliente ausentes no banco legado."""
    from sqlalchemy import inspect, text
    try:
        insp = inspect(db.engine)
        if 'clientes' not in set(insp.get_table_names()):
            return
        cols = {c['name'] for c in insp.get_columns('clientes')}
        alters = []
        if 'telefone' not in cols:
            alters.append('ADD COLUMN telefone VARCHAR(20) NULL')
        if 'responsavel' not in cols:
            alters.append('ADD COLUMN responsavel VARCHAR(100) NULL')
        if 'telefone_responsavel' not in cols:
            alters.append('ADD COLUMN telefone_responsavel VARCHAR(20) NULL')
        if 'ativo' not in cols:
            alters.append('ADD COLUMN ativo TINYINT(1) NOT NULL DEFAULT 1')
        if 'data_criacao' not in cols:
            alters.append('ADD COLUMN data_criacao DATETIME NULL')
        if 'email' not in cols:
            alters.append('ADD COLUMN email VARCHAR(120) NULL')
        if 'habilitado_chamados' not in cols:
            alters.append('ADD COLUMN habilitado_chamados TINYINT(1) NOT NULL DEFAULT 1')
        if 'habilitado_nutricao' not in cols:
            alters.append('ADD COLUMN habilitado_nutricao TINYINT(1) NOT NULL DEFAULT 0')
        for clause in alters:
            db.session.execute(text(f'ALTER TABLE clientes {clause}'))
            db.session.commit()
    except Exception:
        db.session.rollback()


def ensure_pesagem_schema():
    """Garante tabela pesagem_clientes e colunas de cliente nas leituras."""
    from sqlalchemy import inspect, text
    try:
        from models_pesagem import PesagemWhatsAppDestino, PesagemWhatsAppEnvio
        PesagemWhatsAppDestino.__table__.create(db.engine, checkfirst=True)
        PesagemWhatsAppEnvio.__table__.create(db.engine, checkfirst=True)
    except Exception:
        db.session.rollback()
    try:
        insp = inspect(db.engine)
        tables = set(insp.get_table_names())
        if 'pesagem_leituras' not in tables:
            return
        cols = {c['name'] for c in insp.get_columns('pesagem_leituras')}
        if 'cliente_id' not in cols:
            db.session.execute(text('ALTER TABLE pesagem_leituras ADD COLUMN cliente_id INT NULL'))
            db.session.commit()
            cols.add('cliente_id')
        if 'cliente_nome' not in cols:
            db.session.execute(text('ALTER TABLE pesagem_leituras ADD COLUMN cliente_nome VARCHAR(120) NULL'))
            db.session.commit()
            cols.add('cliente_nome')
        for col, ddl in (
            ('tara', 'FLOAT NULL'),
            ('peso_bruto', 'FLOAT NULL'),
            ('peso_liquido', 'FLOAT NULL'),
        ):
            if col not in cols:
                db.session.execute(text(f'ALTER TABLE pesagem_leituras ADD COLUMN {col} {ddl}'))
                db.session.commit()
                cols.add(col)
    except Exception:
        db.session.rollback()


def ensure_logistica_schema():
    """Garante tabelas do Sistema de Controle de Logística e coluna perm_logistica."""
    from sqlalchemy import Boolean, Date, DateTime, Float, Integer, String, Text, inspect, text
    from models_logistica import (
        LogisticaChecklist,
        LogisticaColeta,
        LogisticaColaborador,
        LogisticaEntrega,
        LogisticaFolga,
        LogisticaFolha,
        LogisticaHigiene,
        LogisticaLancamento,
        LogisticaManutencao,
        LogisticaOciosidade,
        LogisticaRevisao,
        LogisticaRota,
        LogisticaVeiculo,
    )
    models_cols = (
        LogisticaVeiculo, LogisticaLancamento, LogisticaManutencao, LogisticaRevisao,
        LogisticaRota, LogisticaEntrega, LogisticaColaborador, LogisticaFolha,
        LogisticaFolga, LogisticaOciosidade, LogisticaChecklist, LogisticaHigiene,
        LogisticaColeta,
    )
    try:
        for model in models_cols:
            model.__table__.create(db.engine, checkfirst=True)
    except Exception as exc:
        db.session.rollback()
        print(f'Aviso ao criar tabelas de logística: {exc}')
    try:
        insp = inspect(db.engine)
        tables = set(insp.get_table_names())
        if 'usuarios' in tables:
            cols = {c['name'] for c in insp.get_columns('usuarios')}
            if 'perm_logistica' not in cols:
                db.session.execute(text(
                    'ALTER TABLE usuarios ADD COLUMN perm_logistica TINYINT(1) NOT NULL DEFAULT 0'
                ))
                db.session.commit()
        extras_por_tabela = {}
        for model in models_cols:
            extras = {}
            for col in model.__table__.columns:
                if col.primary_key:
                    continue
                t = col.type
                if isinstance(t, Text) and not getattr(t, 'length', None):
                    ddl = 'MEDIUMTEXT NULL'
                elif isinstance(t, String):
                    ddl = f'VARCHAR({t.length or 255}) NULL'
                elif isinstance(t, Integer):
                    ddl = 'INT NULL'
                elif isinstance(t, Float):
                    ddl = 'FLOAT NULL DEFAULT 0'
                elif isinstance(t, Boolean):
                    ddl = 'TINYINT(1) NOT NULL DEFAULT 0'
                elif isinstance(t, DateTime):
                    ddl = 'DATETIME NULL'
                elif isinstance(t, Date):
                    ddl = 'DATE NULL'
                else:
                    ddl = 'TEXT NULL'
                extras[col.name] = ddl
            extras_por_tabela[model.__tablename__] = extras
        for tabela, extras in extras_por_tabela.items():
            if tabela not in tables:
                continue
            cols = {c['name'] for c in insp.get_columns(tabela)}
            for col, ddl in extras.items():
                if col in cols:
                    continue
                try:
                    db.session.execute(text(f'ALTER TABLE {tabela} ADD COLUMN `{col}` {ddl}'))
                    db.session.commit()
                    cols.add(col)
                except Exception as exc:
                    db.session.rollback()
                    print(f'Aviso: não foi possível criar {tabela}.{col}: {exc}')
        if 'logistica_rotas' in tables:
            try:
                db.session.execute(text(
                    'ALTER TABLE logistica_rotas MODIFY COLUMN `polyline` MEDIUMTEXT NULL'
                ))
                db.session.commit()
            except Exception as exc:
                db.session.rollback()
                print(f'Aviso ao ampliar logistica_rotas.polyline: {exc}')
    except Exception as exc:
        db.session.rollback()
        print(f'Aviso ao ajustar schema de logística: {exc}')


def ensure_setores_funcao_schema():
    """Cria setores_funcao e semeia os padrões de chamados e nutrição."""
    from sqlalchemy import inspect
    from models import (
        SetorFuncao,
        SETORES_CHAMADO,
        SETORES_NUTRICAO,
        TIPO_SETOR_CHAMADOS,
        TIPO_SETOR_NUTRICAO,
        _fold_setor,
    )
    try:
        insp = inspect(db.engine)
        if 'setores_funcao' not in set(insp.get_table_names()):
            SetorFuncao.__table__.create(db.engine, checkfirst=True)
        seeds = (
            (TIPO_SETOR_CHAMADOS, SETORES_CHAMADO),
            (TIPO_SETOR_NUTRICAO, SETORES_NUTRICAO),
        )
        existentes = SetorFuncao.query.all()
        seen = {(_fold_setor(r.tipo), _fold_setor(r.nome)) for r in existentes}
        for tipo, nomes in seeds:
            for nome in nomes:
                key = (_fold_setor(tipo), _fold_setor(nome))
                if key in seen:
                    continue
                db.session.add(SetorFuncao(tipo=tipo, nome=nome, padrao=True))
                seen.add(key)
        db.session.commit()
    except Exception:
        db.session.rollback()


def ensure_tecnicos_schema():
    """Cria tabelas chamado_setores e chamado_tecnicos e semeia setores padrão."""
    from sqlalchemy import inspect, text
    from models import ChamadoConfig, ChamadoSetor, ChamadoTecnico, ChamadoTecnicoMesa, MesaServico
    SETORES_PADRAO = ['Informática', 'Edificação', 'Elétrica', 'Máquinas', 'Compras']
    try:
        insp = inspect(db.engine)
        tables = set(insp.get_table_names())
        if 'mesas' not in tables:
            MesaServico.__table__.create(db.engine, checkfirst=True)
        if 'chamado_setores' not in tables:
            ChamadoSetor.__table__.create(db.engine, checkfirst=True)
        if 'chamado_tecnicos' not in tables:
            ChamadoTecnico.__table__.create(db.engine, checkfirst=True)
        if 'chamado_tecnico_mesas' not in tables:
            ChamadoTecnicoMesa.__table__.create(db.engine, checkfirst=True)
        if 'chamado_config' not in tables:
            ChamadoConfig.__table__.create(db.engine, checkfirst=True)
        insp = inspect(db.engine)
        tables = set(insp.get_table_names())
        if 'chamado_config' in tables:
            cfg_cols = {c['name'] for c in insp.get_columns('chamado_config')}
            if 'conhecimentos_importados' not in cfg_cols:
                db.session.execute(text(
                    'ALTER TABLE chamado_config ADD COLUMN conhecimentos_importados '
                    'BOOLEAN NOT NULL DEFAULT 0'
                ))
                db.session.commit()
        tables = set(insp.get_table_names())
        if 'chamado_tecnicos' in tables:
            tec_cols = {c['name'] for c in insp.get_columns('chamado_tecnicos')}
            if 'usuario_id' not in tec_cols:
                db.session.execute(text('ALTER TABLE chamado_tecnicos ADD COLUMN usuario_id INT NULL'))
                db.session.commit()
                try:
                    db.session.execute(text(
                        'ALTER TABLE chamado_tecnicos ADD CONSTRAINT fk_chamado_tecnicos_usuario '
                        'FOREIGN KEY (usuario_id) REFERENCES usuarios(id)'
                    ))
                    db.session.commit()
                except Exception:
                    db.session.rollback()
            if 'funcao' not in tec_cols:
                db.session.execute(text('ALTER TABLE chamado_tecnicos ADD COLUMN funcao VARCHAR(20) NULL'))
                db.session.commit()
            if 'whatsapp' not in tec_cols:
                db.session.execute(text('ALTER TABLE chamado_tecnicos ADD COLUMN whatsapp VARCHAR(20) NULL'))
                db.session.commit()
            if 'pode_atribuir' not in tec_cols:
                db.session.execute(text(
                    'ALTER TABLE chamado_tecnicos ADD COLUMN pode_atribuir TINYINT(1) NOT NULL DEFAULT 0'
                ))
                db.session.commit()
        # Add setor_tecnico_id to chamados if missing
        if 'chamados' in tables:
            cols = {c['name'] for c in insp.get_columns('chamados')}
            if 'setor_tecnico_id' not in cols:
                db.session.execute(text('ALTER TABLE chamados ADD COLUMN setor_tecnico_id INT NULL'))
                db.session.commit()
                try:
                    db.session.execute(text(
                        'ALTER TABLE chamados ADD CONSTRAINT fk_chamados_setor_tecnico '
                        'FOREIGN KEY (setor_tecnico_id) REFERENCES chamado_setores(id)'
                    ))
                    db.session.commit()
                except Exception:
                    db.session.rollback()
        # Seed default setores
        for nome in SETORES_PADRAO:
            if not ChamadoSetor.query.filter_by(nome=nome).first():
                db.session.add(ChamadoSetor(nome=nome, ativo=True))
        if not ChamadoConfig.query.first():
            db.session.add(ChamadoConfig(encaminhar_ativo=False))
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        print(f'Aviso ao ajustar schema de técnicos: {exc}')
    try:
        from routes import importar_solucoes_finalizadas
        importar_solucoes_finalizadas()
    except Exception as exc:
        db.session.rollback()
        print(f'Aviso ao importar soluções para conhecimentos: {exc}')


def ensure_cameras_schema():
    """Garante tabela chamado_cameras (cadastro de câmeras)."""
    from sqlalchemy import inspect
    from models import ChamadoCamera, ChamadoSetor
    try:
        insp = inspect(db.engine)
        tables = set(insp.get_table_names())
        if 'chamado_setores' not in tables:
            ChamadoSetor.__table__.create(db.engine, checkfirst=True)
        if 'chamado_cameras' not in tables:
            ChamadoCamera.__table__.create(db.engine, checkfirst=True)
    except Exception:
        db.session.rollback()


def ensure_portoes_schema():
    """Garante tabela chamado_portoes (cadastro de portões)."""
    from sqlalchemy import inspect
    from models import ChamadoPortao, ChamadoSetor
    try:
        insp = inspect(db.engine)
        tables = set(insp.get_table_names())
        if 'chamado_setores' not in tables:
            ChamadoSetor.__table__.create(db.engine, checkfirst=True)
        if 'chamado_portoes' not in tables:
            ChamadoPortao.__table__.create(db.engine, checkfirst=True)
    except Exception:
        db.session.rollback()


def ensure_estoque_schema():
    """Garante tabelas chamado_estoque e chamado_estoque_usos."""
    from sqlalchemy import inspect
    from models import ChamadoEstoque, ChamadoEstoqueUso
    try:
        insp = inspect(db.engine)
        tables = set(insp.get_table_names())
        if 'chamado_estoque' not in tables:
            ChamadoEstoque.__table__.create(db.engine, checkfirst=True)
        if 'chamado_estoque_usos' not in tables:
            ChamadoEstoqueUso.__table__.create(db.engine, checkfirst=True)
    except Exception:
        db.session.rollback()


def ensure_whatsapp_chamado_schema():
    from sqlalchemy import inspect, text
    from models import (
        WhatsAppChamadoConfig,
        WhatsAppChamadoUsuario,
        WhatsAppChamadoLog,
    )
    try:
        WhatsAppChamadoConfig.__table__.create(db.engine, checkfirst=True)
        WhatsAppChamadoUsuario.__table__.create(db.engine, checkfirst=True)
        WhatsAppChamadoLog.__table__.create(db.engine, checkfirst=True)
        insp = inspect(db.engine)
        if 'whatsapp_chamado_config' in set(insp.get_table_names()):
            cols = {c['name'] for c in insp.get_columns('whatsapp_chamado_config')}
            if 'aviso_tecnico_ativo' not in cols:
                db.session.execute(text(
                    'ALTER TABLE whatsapp_chamado_config '
                    'ADD COLUMN aviso_tecnico_ativo BOOLEAN NOT NULL DEFAULT 1'
                ))
                db.session.commit()
            if 'mensagem_encaminhamento_tecnico' not in cols:
                db.session.execute(text(
                    'ALTER TABLE whatsapp_chamado_config '
                    'ADD COLUMN mensagem_encaminhamento_tecnico TEXT NULL'
                ))
                db.session.commit()
        if not WhatsAppChamadoConfig.query.first():
            db.session.add(WhatsAppChamadoConfig(ativo=True, aviso_tecnico_ativo=True))
            db.session.commit()
    except Exception:
        db.session.rollback()


def ensure_operacao_chamados_schema():
    """Tabelas e sementes: mesas, SLA, contratos, mensagens, automações, pastas."""
    from sqlalchemy import inspect, text
    from models import (
        MesaServico,
        SlaPrioridade,
        ChamadoAutomacao,
        ConhecimentoPasta,
        PASTA_CONHECIMENTO_PADRAO,
        STATUS_ENCAMINHADO,
    )
    try:
        insp = inspect(db.engine)
        tables = set(insp.get_table_names())
        if 'mesas' not in tables:
            MesaServico.__table__.create(db.engine, checkfirst=True)
        if 'sla_prioridades' not in tables:
            SlaPrioridade.__table__.create(db.engine, checkfirst=True)
        if 'contratos' not in tables:
            from models import Contrato
            Contrato.__table__.create(db.engine, checkfirst=True)
        if 'chamado_mensagens' not in tables:
            from models import ChamadoMensagem
            ChamadoMensagem.__table__.create(db.engine, checkfirst=True)
        if 'chamado_automacoes' not in tables:
            ChamadoAutomacao.__table__.create(db.engine, checkfirst=True)
        if 'conhecimento_pastas' not in tables:
            ConhecimentoPasta.__table__.create(db.engine, checkfirst=True)
        insp = inspect(db.engine)
        if 'contratos' in set(insp.get_table_names()):
            ccols = {c['name'] for c in insp.get_columns('contratos')}
            if 'sla_atendimento_horas' not in ccols:
                db.session.execute(text('ALTER TABLE contratos ADD COLUMN sla_atendimento_horas INT NULL'))
                db.session.commit()
            if 'sla_solucao_horas' not in ccols:
                db.session.execute(text('ALTER TABLE contratos ADD COLUMN sla_solucao_horas INT NULL'))
                db.session.commit()
        if 'chamados' in set(insp.get_table_names()):
            cols = {c['name'] for c in insp.get_columns('chamados')}
            if 'mesa_id' not in cols:
                db.session.execute(text('ALTER TABLE chamados ADD COLUMN mesa_id INT NULL'))
                db.session.commit()
            if 'contrato_id' not in cols:
                db.session.execute(text('ALTER TABLE chamados ADD COLUMN contrato_id INT NULL'))
                db.session.commit()
            try:
                db.session.execute(text(
                    'ALTER TABLE chamados ADD CONSTRAINT fk_chamados_mesa '
                    'FOREIGN KEY (mesa_id) REFERENCES mesas(id)'
                ))
                db.session.commit()
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(text(
                    'ALTER TABLE chamados ADD CONSTRAINT fk_chamados_contrato '
                    'FOREIGN KEY (contrato_id) REFERENCES contratos(id)'
                ))
                db.session.commit()
            except Exception:
                db.session.rollback()
        from models import migrar_mesa_suporte_para_informatica
        migrar_mesa_suporte_para_informatica()
        for pri, horas in (('Alta', (4, 8)), ('Normal', (8, 24)), ('Baixa', (24, 72))):
            row = SlaPrioridade.query.filter_by(prioridade=pri).first()
            if not row:
                db.session.add(SlaPrioridade(
                    prioridade=pri,
                    prazo_atendimento_horas=horas[0],
                    prazo_solucao_horas=horas[1],
                ))
        if not ConhecimentoPasta.query.filter_by(nome=PASTA_CONHECIMENTO_PADRAO).first():
            db.session.add(ConhecimentoPasta(nome=PASTA_CONHECIMENTO_PADRAO))
        if not ChamadoAutomacao.query.first():
            db.session.add(ChamadoAutomacao(
                nome='Prioridade Alta — nota na abertura',
                gatilho='criar',
                prioridade_quando='Alta',
                acao='mensagem',
                mensagem_padrao='Ticket de prioridade Alta. Atenção ao SLA de atendimento e solução.',
                ativa=True,
            ))
            db.session.add(ChamadoAutomacao(
                nome='Encaminhado — nota na timeline',
                gatilho='status',
                status_quando=STATUS_ENCAMINHADO,
                acao='mensagem',
                mensagem_padrao='Ticket encaminhado. Acompanhe o setor de destino.',
                ativa=True,
            ))
        db.session.commit()
    except Exception:
        db.session.rollback()
    try:
        from integracao_manutencao import alinhar_chamados_em_integracao
        alinhar_chamados_em_integracao()
    except Exception:
        db.session.rollback()


if __name__ == '__main__':
    from password_utils import generate_password_hash

    app = create_app()
    pasta = os.path.dirname(os.path.abspath(__file__))
    print('========================================')
    print('  São Geraldo Service — projeto meuapp')
    print(f'  Pasta: {pasta}')
    print(f'  rev:   {_app_revision() or "sem-git"}')
    print('  Se a pasta acima não for o clone git,')
    print('  você está no projeto antigo.')
    print('========================================')
    with app.app_context():
        db.create_all()
        ensure_usuarios_schema()
        ensure_clientes_schema()
        ensure_chamados_schema()
        ensure_equipamentos_schema()
        ensure_pesagem_schema()
        ensure_logistica_schema()
        ensure_setores_funcao_schema()
        ensure_operacao_chamados_schema()
        ensure_tecnicos_schema()
        ensure_cameras_schema()
        ensure_portoes_schema()
        ensure_estoque_schema()
        ensure_whatsapp_chamado_schema()
        from nutricao_tenant import ensure_nutricao_cliente_schema
        ensure_nutricao_cliente_schema()
        from nutricao_service import seed_nutricao
        from routes_pesagem import seed_pesagem
        from routes_logistica import seed_logistica
        from routes_acesso import seed_acesso
        from audit_service import ensure_audit_table
        seed_nutricao()
        seed_pesagem()
        seed_logistica()
        seed_acesso()
        ensure_audit_table()
        try:
            from permissions_sistemas import garantir_acesso_master
            garantir_acesso_master()
        except Exception as exc:
            print(f"Aviso ao criar acesso master: {exc}")
        if not Usuario.query.first():
            admin = Usuario(
                nome='Admin',
                email='admin@example.com',
                senha=generate_password_hash('admin'),
                tipo='admin'
            )
            db.session.add(admin)
            db.session.commit()
            print("Default admin user created: email=admin@example.com, password=admin")

    from whatsapp_pesagem import start_background
    start_background(app)
    try:
        from equipamento_service import start_preventiva_background
        start_preventiva_background(app)
    except Exception as extra:
        print(f"Aviso ao iniciar preventiva de equipamentos: {extra}")
    try:
        from backup_service import start_backup_background
        start_backup_background(app)
    except Exception as extra:
        print(f"Aviso ao iniciar backup diário: {extra}")

    host = os.environ.get('HOST', '0.0.0.0')
    port = int(os.environ.get('PORT', '80'))
    https_port = int(os.environ.get('HTTPS_PORT', '443'))
    enable_https = os.environ.get('ENABLE_HTTPS', '1').strip().lower() not in ('0', 'false', 'no')

    if enable_https:
        run_http_and_https(app, host=host, http_port=port, https_port=https_port)
    else:
        print(f"Servidor em http://{host}:{port}/ (acesse http://localhost/ )")
        app.run(host=host, port=port, debug=True, use_reloader=False, threaded=True)
