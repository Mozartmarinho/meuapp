#!/usr/bin/env python3
"""Copia o cadastro de estoque e produtos de Bonsucesso para Ipanema.

Só o cadastro. Quantidade em estoque no destino fica zerada.
Pacientes, mapa e saldo de cada hospital continuam separados.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402
from nutricao_service import copiar_cadastro_estoque_produtos  # noqa: E402
from nutricao_tenant import HFB_NOME, HFI_NOME  # noqa: E402


def main():
    app = create_app()
    with app.app_context():
        resumo = copiar_cadastro_estoque_produtos(HFB_NOME, HFI_NOME)
    print(
        f"Destino: {resumo['destino']} | estoque: {resumo['estoque']} | "
        f"produtos copiados: {resumo['produtos_copiados']} | "
        f"já existiam: {resumo['produtos_ja_existiam']} | "
        f"estoques: {resumo['estoques']} | grupos: {resumo['grupos']}"
    )


if __name__ == '__main__':
    main()
