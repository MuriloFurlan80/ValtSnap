# ValtSnap

**Aplicativo gratuito e de código aberto para Linux e GNOME.** O ValtSnap é um projeto educacional em Python para estudar como criar uma interface com GTK 4 e libadwaita, criptografar cópias de pastas e empacotar um aplicativo como Snap.

Qualquer pessoa pode usar, estudar, modificar e compartilhar o código sob a [licença MIT](LICENSE). A licença também permite uso comercial. Ao distribuir cópias ou partes substanciais do código, mantenha os avisos de direitos autorais e de licença.

## Versão Python local 0.6.0 • experimental

**Use somente dados de teste com backup.** Ao confirmar a movimentação, o aplicativo remove os arquivos originais sem passar pela lixeira. A exclusão começa depois de gravar, abrir e verificar a cópia criptografada. Feche outros programas que possam modificar a pasta e evite pastas sincronizadas. Uma interrupção durante a remoção pode deixar parte da origem no disco. Confira o cofre e o destino antes de repetir a operação. A exclusão não garante apagamento físico dos dados ou de backups.

### Recuperação na versão 0.6.0

- **Transferência interrompida** aparece em Minhas pastas se a remoção dos originais não terminou. Confira a origem e o backup. **Manter os originais restantes** deixa os itens que sobraram acessíveis sem senha e conserva a cópia no cofre. **Verificar e remover originais** verifica o conteúdo do cofre e compara o que resta antes de retomar. Se houver diferenças, mantenha os originais e restaure a cópia em outro destino. Inclua os arquivos `.moving` no backup e evite abrir o cofre em versões anteriores.
- **Salvar como** pode deixar uma segunda versão na pasta temporária da edição individual. Feche o editor e encerre o acesso. Se houver itens extras, use **Mostrar pasta** para copiá-los para outro lugar ou **Guardar no cofre** para criar uma pasta independente chamada `Recuperado-…`. Essa cópia inclui apenas o conteúdo temporário que ainda existe. Uma pasta vazia será removida. Para descartar uma edição, confira primeiro se salvou tudo o que precisa.
- **Limpeza interrompida** durante o acesso pelo Nautilus permite tentar encerrar de novo. A remoção parcial não é sincronizada como exclusão. A verificação periódica da pasta roda em segundo plano.
- **Revisar sessão interrompida** aparece após desbloquear se ainda houver diretórios temporários privados identificados pela versão 0.6 deste cofre. Recupere-os antes de sair do Linux. A memória temporária pode desaparecer ao reiniciar ou encerrar a sessão. A descoberta não inclui sessões antigas da versão 0.5 nem pastas temporárias movidas ou renomeadas.

Não há histórico automático. Exclusões feitas no Nautilus durante uma sessão normal continuam a ser sincronizadas. Feche os editores antes de encerrar o acesso. Um aplicativo com o arquivo ainda aberto pode escrever depois da verificação final.

### Guia rápido

Na primeira abertura desta versão, o guia usa uma pasta fictícia chamada **Viagem** para explicar o cofre em quatro etapas. Você pode pular, voltar ou avançar sem alterar seus arquivos. Para rever o guia, clique no botão de ajuda na barra superior ou pressione **F1**. Use as setas para navegar e **Esc** para sair.

| O que você quer fazer | Onde clicar |
| --- | --- |
| Proteger uma pasta de teste com backup | **Enviar para o ValtSnap** e depois **Mover para o cofre** |
| Usar os arquivos temporariamente | **Abrir no Nautilus** |
| Fechar a cópia temporária após terminar | **Salvar e encerrar acesso** no ValtSnap |
| Devolver a pasta ao sistema, acessível sem senha | **Soltar pasta para o sistema padrão** |

### Arquivos grandes e compatibilidade

A versão 0.5 remove o limite de 64 MiB por pasta. Importar, verificar e restaurar arquivos usa blocos de 1 MiB. O limite agora é de 10.000 itens por pasta e 64 MiB de índice criptografado. Reserve espaço em disco para uma segunda cópia durante gravações. Salvar uma edição ainda regrava o contêiner inteiro.

Abrir pelo Nautilus exige espaço temporário para toda a pasta. Para reduzir esse uso, abra apenas o arquivo desejado. A edição individual precisa de espaço temporário para o arquivo. A opção FUSE de leitura sob demanda exige permissão de montagem. Sem espaço temporário, restaure a pasta em um disco com espaço suficiente.

Antes de atualizar, encerre as sessões e faça backup do cofre completo, incluindo `chaves.v1`. As pastas antigas continuam legíveis e só são convertidas quando uma alteração é salva. A versão 0.4.1 não abre o novo formato. Não use versões diferentes ao mesmo tempo.

Dentro do ValtSnap, RAR usa o File Roller quando instalado, sem mudar a associação do GNOME. Scripts SH, Bash, Zsh, Python e JavaScript abrem em prévia de texto UTF-8 de até 256 KiB. No Nautilus valem as associações do sistema.

## Executar no Ubuntu 24.04 ou posterior

Dependências do sistema, se ainda não estiverem instaladas

```sh
sudo apt install python3 python3-gi python3-cryptography gir1.2-gtk-4.0 gir1.2-adw-1 fuse3 python3-pyfuse3
```

Dentro do diretório ValtSnap, em uma sessão gráfica

```sh
python3 src/main.py
```

1. Cadastre uma frase longa e única de pelo menos 12 caracteres. Anote a chave exibida uma única vez e guarde-a separadamente. Ela é reutilizável e permite substituir a senha.
2. Desbloqueie e escolha uma pasta de teste em Documentos. O cofre fica em `~/ValtSnap-Cofre`, que permanece visível e contém dados cifrados. Confirme a movimentação apenas depois de conferir o caminho.
3. Selecione **Abrir no Nautilus** para gerenciar a pasta inteira ou escolha um arquivo e confira o aplicativo padrão identificado pelo GNOME. Escolha o modo de acesso descrito abaixo. O ícone de prévia permite ler textos UTF-8 de até 256 KiB dentro do ValtSnap.
4. Clique com o botão direito ou use o menu da linha e escolha **Soltar pasta para o sistema padrão**. A pasta volta ao local original ou a outro destino escolhido. O app não sobrescreve uma pasta existente. Depois de verificar a restauração, remove a cópia cifrada. Para cópias da versão 0.1, selecione o destino manualmente.
5. Em Esqueci a senha, digite a chave de recuperação e uma nova senha. A chave continua válida. Sem a senha e sem a chave, não há recuperação. A perda de chaves.v1 também impede o acesso. Para backup, copie o diretório inteiro com o aplicativo fechado. Versões anteriores do cabeçalho continuam válidas com a senha anterior.

## Compatibilidade com o visualizador de imagens do GNOME

O perfil AppArmor do Loupe no Ubuntu pode bloquear imagens em `/run/user`. Desde a versão 0.4.1, o ValtSnap prefere uma pasta aleatória privada (modo 0700) em `/tmp` quando esse diretório pertence ao sistema, tem modo 1777 e está em tmpfs. Caso contrário, usa o diretório privado da sessão em tmpfs, onde o Loupe pode continuar sem acesso. O aplicativo não altera políticas do AppArmor. Em caso de encerramento forçado, o conteúdo temporário em `/tmp` pode permanecer até a reinicialização.

## Adicionar e retirar arquivos pelo Nautilus

Abra uma pasta no ValtSnap e clique em **Abrir no Nautilus**. Uma pasta vazia também funciona. A sessão cria uma cópia temporária descriptografada de todo o conteúdo em uma pasta privada em tmpfs. Enquanto ela está aberta, outros programas da sessão têm acesso à cópia.

- Para adicionar, copie arquivos para a janela do Nautilus. Prefira copiar e aguarde **Sincronizado com o cofre** antes de remover a origem.
- Para retirar, recorte e cole em outra pasta. O arquivo retirado ficará sem proteção. Para manter uma cópia no cofre, copie em vez de recortar.
- O app verifica as mudanças a cada dois segundos. Renomeações e exclusões também serão sincronizadas. Não renomeie nem mova a própria pasta temporária. Evite links e respeite o limite de 10.000 itens.
- Aguarde o fim das transferências, feche os documentos e use **Salvar e encerrar acesso** no ValtSnap. Fechar apenas a janela do Nautilus mantém a sessão ativa. Bloquear ou fechar normalmente o ValtSnap também salva e remove a cópia temporária. Se houver falha, preserve os arquivos em outro local antes de sair.

Uma interrupção abrupta pode deixar conteúdo sem criptografia em `/tmp/.valtsnap-*` ou `$XDG_RUNTIME_DIR/.valtsnap-*` e perder alterações ainda não sincronizadas. Use apenas dados de teste com backup.

## Acesso temporário pelo aplicativo padrão

No modo de arquivo individual, o ValtSnap disponibiliza **um arquivo de cada vez**. A pasta inteira continua criptografada. Abra apenas documentos confiáveis. Algumas extensões e tipos executáveis são bloqueados, mas não há análise de conteúdo malicioso.

- **Abrir somente para leitura** cria um volume virtual somente leitura para o arquivo selecionado. Exige pyfuse3, acesso ao dispositivo FUSE e permissão para montagem. Se falhar, selecione explicitamente o outro modo. A montagem real ainda precisa ser validada.
- **Abrir e editar em memória** cria uma cópia sem criptografia em um diretório privado em tmpfs. Salve no mesmo arquivo. O ValtSnap verifica mudanças a cada dois segundos e recriptografa o conteúdo depois de observar uma versão estável. Aguarde a confirmação de sincronização. Itens extras não entram na sincronização automática. Use a recuperação descrita acima.
- Feche o arquivo no aplicativo externo e escolha **Encerrar acesso** ou bloqueie o cofre. A edição passa por uma última verificação antes de remover a cópia temporária. Em caso de falha, inclusive arquivo vazio, conflito ou limite excedido, o cofre continua aberto. Salve as alterações em outro lugar antes de descartá-las.

Outros processos da mesma conta podem acessar o documento durante a sessão. O bloqueio não fecha o aplicativo externo nem revoga dados que ele já leu. Editores podem gravar históricos e backups. O tmpfs pode usar swap. Se o ValtSnap for encerrado à força, cópias temporárias em `/tmp/.valtsnap-*` ou `$XDG_RUNTIME_DIR/.valtsnap-*` podem permanecer após o logout. Não use com informações sensíveis.

## Integração opcional com o Arquivos do GNOME

Para a versão Python local, feche o ValtSnap e execute na raiz do projeto.

```sh
install -d ~/.local/share/valtsnap ~/.local/share/nautilus/scripts
install -m 644 src/main.py src/guide.py src/access.py src/storage.py src/vault.py src/valtsnap.svg ~/.local/share/valtsnap/
install -m 755 nautilus/send.py "$HOME/.local/share/nautilus/scripts/Enviar para o ValtSnap"
```

Clique com o botão direito em uma única pasta local e escolha **Scripts → Enviar para o ValtSnap**. Para adicionar o submenu **ValtSnap** com **Enviar para o ValtSnap** e **Abrir cofre**, instale a extensão opcional e reinicie o Arquivos quando não houver transferências em andamento.

```sh
sudo apt install python3-nautilus
install -D -m 644 nautilus/valtsnap.py ~/.local/share/nautilus-python/extensions/valtsnap.py
```

Essa integração usa a instalação Python local. A versão Snap continua experimental.

## Escopo e riscos

Arquivos comuns e pastas locais, até 10.000 itens por pasta protegida. Links simbólicos e arquivos especiais interrompem a importação. Mantenha a origem estável durante a cópia. Permissões, datas e atributos estendidos não são preservados.

O formato V2 usa AES-256-GCM com uma chave aleatória nova por arquivo a cada gravação, contadores por bloco e um índice cifrado e autenticado que guarda nomes, tamanhos e chaves. O formato V1 permanece disponível para leitura. A chave mestra aleatória é protegida por senha via scrypt (N=131072, r=8, p=1) e separadamente pela chave aleatória de recuperação de 256 bits. Biblioteca cryptography. O tamanho, a quantidade e os horários das cópias podem ser observados. Não há proteção contra exclusão, reversão a backups antigos, processos com acesso à sessão, captura de tela ou leitura de memória. O bloqueio não limpa memória, swap ou área de transferência de forma garantida. Não houve auditoria independente.

## Verificar

```sh
PYTHONPATH=src python3 -B -m unittest discover -s tests -v
PYTHONPATH=src python3 -B tests/gui.py
PYTHONPATH=src python3 -B tests/recovery_gui.py
PYTHONPATH=src python3 -B tests/nautilus_gui.py
```

Os três últimos comandos usam dados temporários em uma sessão GNOME. O último abre o Nautilus. Feche outras instâncias antes do teste.

## Snap experimental 0.6.0 para amd64

O nome `valtsnap` foi registrado. Este pacote de teste usa `core24`, confinamento `strict` e um cofre separado em `~/ValtSnap-Cofre-Teste`. Use somente uma pasta descartável em Documentos. Guarde a chave de recuperação deste cofre separadamente.

A interface `home` permite importar e restaurar pastas locais. A prévia interna aceita textos UTF-8 de até 256 KiB em formatos compatíveis. Para editar ou abrir em outro aplicativo, restaure a pasta. A integração com o Nautilus e a montagem FUSE descritas acima pertencem à versão local.

Para gerar o pacote na raiz do projeto, use `snapcraft pack` ou, com snapd e python3-yaml em amd64, `python3 snap/pack-local.py`. O segundo comando grava o arquivo no diretório acima do projeto e usa os componentes Python e cryptography do core24, além dos snaps de conteúdo GNOME e Mesa.

Antes de distribuir, teste a instalação confinada em uma máquina descartável. Confira `snap connections valtsnap`, crie um cofre, mova uma pasta de teste, reinicie o aplicativo, leia a prévia e restaure a pasta. Compare os arquivos com o backup. A validação do conteúdo extraído do pacote não testa as permissões do snapd.

Referências para desenvolvimento

- https://developer.gnome.org/hig/
- https://snapcraft.io/docs/reference/interfaces/home-interface/
- https://cryptography.io/en/latest/hazmat/primitives/aead/
