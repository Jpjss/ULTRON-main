# MantisBT no ULTRON para Windows

## Configurar

1. Em um clone novo, rode `INSTALAR.bat`. Em instalações existentes, use `.venv\Scripts\python.exe -m pip install -r requirements.txt` se o Zeep ainda não estiver instalado.
2. Execute `CONFIGURAR_MANTIS.bat` e confira o endereço da empresa. O configurador lê a URL do arquivo `.env` na raiz do projeto ou pergunta se ela estiver ausente.
3. Prefira HTTPS. Por HTTP, terceiros na rota podem ler ou alterar o tráfego, inclusive senha e chamados. O configurador exige digitar HTTP antes de qualquer conexão nesse modo. Digite a senha apenas na janela local, somente se a empresa autorizar essa forma de acesso.
4. Após consultar os projetos com sucesso, o configurador guarda o login com DPAPI em `config/mantis.dpapi` e ativa a integração. Escolha se deseja a contagem no briefing e reinicie o ULTRON.

### Arquivo .env opcional

    MANTIS_ENABLED=false
    MANTIS_SOAP_URL=https://empresa.exemplo/api/soap/mantisconnect.php
    MANTIS_USERNAME=
    MANTIS_PASSWORD=
    MANTIS_TIMEOUT_SECONDS=30
    MANTIS_PAGE_SIZE=50

Deixe a senha vazia para usar a configuração criptografada. O login salvo fica vinculado ao endereço aprovado. Se informar a senha diretamente no arquivo, ela ficará em texto simples. Nesse modo a integração exige `MANTIS_ENABLED=true` e HTTP exige também `MANTIS_ALLOW_HTTP=true`. Prefira o configurador e HTTPS. O tempo limite por operação de rede aceita de 1 a 120 segundos. A página aceita de 1 a 200 chamados.

Para desativar, use `MANTIS_ENABLED=false`. Para remover a credencial local, feche o ULTRON, remova `config/mantis.dpapi` e limpe qualquer senha do arquivo. O Git ignora ambos. Em outro computador, configure novamente.

## Consultas

- “Ultron, leia o chamado 123 no Mantis.”
- “Liste meus chamados no Mantis.”
- “Mostre os projetos do Mantis.”
- “Quais são as categorias do projeto 5 no Mantis?”
- “Liste os chamados do projeto 5 com a palavra faturamento no Mantis.”

As duas primeiras frases têm atendimento local no modo personalizado. A leitura do chamado resume a descrição e até três observações. Outras consultas podem usar o modelo configurado para interpretar o pedido e exibir o resultado na tela. Evite incluir informações confidenciais em comandos enviados a serviços de IA. As falas e respostas podem permanecer no histórico do ULTRON.

“Liste os chamados atribuídos a mim” e o briefing usam o filtro global de responsável atual. O plugin tenta identificar um único filtro desse tipo. Para selecionar um filtro salvo específico, defina `MANTIS_ASSIGNED_FILTER_ID` no arquivo local `.env`. O plugin confere o login do responsável em cada resultado. Os critérios do filtro salvo podem restringir o resultado.

O briefing permanece pessoal e usa a primeira página do filtro individual. As consultas gerais só são executadas quando solicitadas. Exemplos de comandos por voz ou texto no modo personalizado incluem

- “Quantos chamados o João tem pendentes?”
- “Liste os chamados sem responsável.”
- “Liste os chamados com estado de Novo.” (qualquer data de abertura)
- “Quais chamados foram abertos hoje?”
- “Mostre o ranking de chamados por responsável.”
- “Liste os chamados urgentes.”
- “Liste os chamados atrasados.”
- “Liste os chamados do cliente ABC.”
- “Quais clientes possuem chamados aguardando atendimento?”
- “Liste os chamados resolvidos este mês.”

Para consultas entre projetos, o plugin procura um filtro global sem restrição de responsável. Se houver vários, salve o filtro desejado como `ULTRON Geral` ou defina `MANTIS_GENERAL_FILTER_ID` no arquivo local `.env`. Escolha todos os projetos e todos os status para ampliar a cobertura. O filtro individual não muda. A busca por cliente verifica o campo de cliente, o projeto e o texto do chamado. A lista por cliente usa o projeto quando falta esse campo.

Os relatórios contam somente os chamados que o servidor retornar. A consulta por estado ou de chamados sem responsável, sem filtros adicionais, lê apenas cabeçalhos em páginas de 200 registros. Ela solicita até 20 páginas e para de pedir novas páginas após 38 segundos. As demais consultas gerais leem até cinco páginas e param de pedir novas páginas após 18 segundos. O ULTRON informa quando o resultado é parcial. Para continuar, repita o pedido com a página indicada, por exemplo “Liste os chamados urgentes no Mantis a partir da página 6”. As contagens valem para as páginas consultadas. As listas mostram até cinco chamados e os agrupamentos até dez nomes.

O ranking considera pendências atribuídas com status inferior a 80. Urgência inclui prioridades 50 e 60. Atrasos usam o vencimento ou o campo Previsão de Conclusão. A contagem mensal precisa de uma data de resolução explícita. A última alteração pode ter ocorrido depois da resolução e não serve para esse cálculo.

## Último chamado de um cliente

Diga “Mostre o último chamado aberto para o cliente Loja Azul sobre certificado digital”. O ULTRON identifica o projeto pelo nome, procura as palavras do assunto no título e na descrição e compara a data de abertura dos resultados. Não restringe a busca ao estado Novo. O resultado se limita aos registros que o servidor devolve para o projeto. Em caso de nomes ambíguos, informe o nome completo.

## Chamados semelhantes

Depois de consultar um chamado, diga “Consegue listar os chamados que têm o mesmo erro em seu escopo?”. No modo personalizado, o ULTRON usa o número da última consulta individual confirmada na sessão. Também é possível pedir “Liste os chamados com o mesmo erro do chamado 123”.

A comparação local busca códigos de erro e palavras em comum nos títulos e descrições. Ela exclui o próprio chamado e indica possíveis correspondências, sem confirmar uma causa comum. A busca usa o filtro geral ou o projeto indicado, em páginas de pelo menos 100 registros, até 20 páginas. Após 38 segundos, deixa de solicitar novas páginas e informa se a busca ficou parcial.

## Alterações

- “Adicione ao chamado 123 no Mantis a observação ‘Aguardando validação’.”
- “Altere o status do chamado 123 no Mantis para Resolvido.”
- “Crie um chamado no Mantis, projeto 5, categoria Fiscal, título Erro de impressão, descrição A prévia da nota está em branco.”

Confira o número, a visibilidade e o conteúdo antes de confirmar na tela. Observações usam a visibilidade padrão do servidor. Cancelar ou deixar a confirmação expirar impede a gravação. Se uma gravação ficar sem confirmação, confira o Mantis antes de repetir.
