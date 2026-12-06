# YNOVA SAP Automation Studio 0.1.0

Aplicativo desktop para homologação do cadastro assistido de locais de instalação no SAP Fiori nativo. O pacote contém o código-fonte, o modelo inicial de mapeamento IL01, o esquema JSON, testes e a receita do instalador por usuário para Windows x64.

## Gerar o instalador

Em uma máquina de build Windows x64 com Python 3.12 e Inno Setup 6, extraia o pacote e execute no PowerShell:

```powershell
.\build-windows.ps1
```

O processo de build baixa as dependências e o Chromium, executa os testes e gera `release\YNOVA_Automation_Setup.exe`. A receita empacota o runtime, as dependências e o Chromium para instalação sem download na estação de destino. O workflow incluído pode gerar o mesmo artefato em um repositório GitHub. O EXE precisa ser compilado e validado em Windows antes da distribuição.

Para desenvolvimento, instale as dependências de `requirements.txt`, execute `python -m playwright install chromium` e abra `python main.py`. A interface requer uma sessão gráfica e Tcl/Tk. Execute os testes com `python -m unittest discover -s tests -v`.

## Configurar o ambiente e o modelo

1. Abra **Gestão → Ambientes SAP**, crie o ambiente **Qualidade** e informe a URL HTTPS do aplicativo Fiori autorizado. Use a URL que abre o estado inicial do procedimento. Quando aplicável, inclua os parâmetros organizacionais ou de mandante na URL oficial ou no modelo. Idioma e mandante na ficha são informativos.
2. Abra **Operação → Conexão SAP**, escolha o ambiente e clique em **Conectar**. Faça login e MFA na janela do navegador.
3. Abra **Automações → Modelos** e use **Novo / duplicar** para criar um modelo de homologação a partir do IL01. O modelo inicial mapeia a aba Cadastro, cabeçalhos na linha 7, dados na linha 8 e colunas B a I. Valide a aplicação de F, H e I com o responsável SAP.
4. Em **Mapeamento**, inclua categoria, centros e demais campos exigidos. Use o campo `pai` para um local superior explícito, se houver. Configure formatos e obrigatoriedade conforme as regras do ambiente. Identificadores extensos ou de formato complexo devem vir como texto na planilha. Revise todas as fórmulas antes de exportar o Excel.
5. Em **Gravador e ações**, abra **Indicadores SAP** e informe os seletores da sessão, da consulta, da gravação e do descarte. Com a sessão autenticada e o marcador configurado, capture ações e insira-as na fase escolhida. A captura registra seletores e tipos de controles na página principal. Associe o campo de origem a cada ação de preenchimento no editor.
6. Faça a fase `lookup` começar por `reset`. Preencha o filtro com `tag` e dispare a pesquisa. Configure dois indicadores mutuamente exclusivos para resultado encontrado e vazio, além do seletor da TAG exata. Configure `open` para abrir a criação, `fill` para preencher e validar os campos e `discard` para cancelar e confirmar a saída. Mantenha o clique Salvar reservado ao indicador próprio.
7. Em **Testes**, consulte uma TAG existente e outra ausente. Após validar o descarte e confirmar que o aplicativo deixa de manter rascunho, simule os registros amostrais em Qualidade. Salve a versão do modelo e confira todos os campos cadastrados em um piloto autorizado.

Use seletores Playwright estáveis. Para controles que exigem seleção em uma ajuda de pesquisa, modele o clique de abertura, filtro, escolha inequívoca e conferência do valor. Use ações `value` e `text` para conferência após o preenchimento. Aplique `when` para executar a ação apenas quando o campo indicado estiver preenchido. Em aplicações que gravam rascunhos automaticamente, a confirmação de descarte precisa cobrir a exclusão do rascunho no SAP.

## Executar e recuperar um lote

- Em **Operação**, escolha o arquivo, a aba e o intervalo. Importe, valide, selecione as linhas desejadas e execute uma simulação. A edição por duplo clique atua somente sobre a cópia de trabalho.
- Para salvar, importe a base novamente, valide e inicie o lote efetivo. Confira ambiente e quantidade no diálogo. Produção exige um cadastro confirmado em Qualidade com a mesma versão e conteúdo do modelo.
- **Pausar** e **Parar** atuam entre registros. Retome um lote em **Gestão → Histórico → Abrir lote** e conecte o navegador com a configuração registrada. O botão **Reprocessar** reconsidera erros de tentativas anteriores à gravação.
- **REVISAO** requer conferência. Em **Gestão → Reconciliar revisão**, a consulta no SAP pode confirmar que a TAG existe. Caso permaneça ausente, confira sessão, rascunho e estado do cadastro no SAP antes de montar um novo lote. Um resultado ambíguo nunca é reenviado automaticamente.
- Exporte os resultados em XLSX/CSV. Consulte os eventos com data e tentativa em **Gestão → Detalhes**. Faça backup com regularidade. A restauração salva a cópia anterior do banco como `antes_da_restauracao.sqlite3`.

## Estado da entrega

Esta versão usa Tkinter com Segoe UI em substituição ao PySide6 do PRD. A trilha de evidências implementada é textual no SQLite. Capturas de tela anexadas, retenção automática, tema e diretório padrão configurável permanecem abertos. O gravador captura interações com seletores estáveis no documento principal. A gravação de navegação entre páginas, a cobertura de iFrames, a comparação completa campo a campo e o teste interativo de etapa isolada dependem de evolução adicional. O bloco opcional `compare` no JSON permite conferir campos visíveis nos resultados da consulta de objetos existentes.

O código foi testado com planilhas sintéticas, banco local e um adaptador SAP simulado. O teste Chromium incluído requer um navegador funcional. Instalação em Windows limpo, validação da interface em Windows e homologação no SAP do cliente permanecem pendentes. O modelo inicial não tem seletores reais de operação. Consulte `HOMOLOGACAO.md` para os itens a validar com o cliente.
