# ValtSnap

**Aplicativo gratuito e de código aberto para Linux e GNOME.** O ValtSnap é um projeto educacional em Python para estudar como criar uma interface com GTK 4 e libadwaita, criptografar cópias de pastas e empacotar um aplicativo como Snap.

Qualquer pessoa pode usar, estudar, modificar e compartilhar o código sob a [licença MIT](LICENSE). A licença também permite uso comercial. Ao distribuir cópias ou partes substanciais do código, mantenha os avisos de direitos autorais e de licença.

## Versão 0.2.0 • experimental

**Use somente dados de teste com backup.** Ao confirmar a movimentação, o aplicativo remove os arquivos originais sem passar pela lixeira. A exclusão começa depois de gravar, abrir e verificar a cópia criptografada. Feche outros programas que possam modificar a pasta e evite pastas sincronizadas. Uma interrupção durante a remoção pode deixar parte da origem no disco. Confira o cofre e o destino antes de repetir a operação. A exclusão não garante apagamento físico dos dados ou de backups.

## Executar no Ubuntu 24.04 ou posterior

Dependências do sistema, se ainda não estiverem instaladas

```sh
sudo apt install python3 python3-gi python3-cryptography gir1.2-gtk-4.0 gir1.2-adw-1
```

Dentro do diretório ValtSnap, em uma sessão gráfica

```sh
python3 src/main.py
```

1. Cadastre uma frase longa e única de pelo menos 12 caracteres. Anote a chave exibida uma única vez e guarde-a separadamente. Ela é reutilizável e permite substituir a senha.
2. Desbloqueie e escolha uma pasta de teste em Documentos. O cofre fica em `~/ValtSnap-Cofre`, que permanece visível e contém dados cifrados. Confirme a movimentação apenas depois de conferir o caminho.
3. Abra uma pasta para consultar arquivos e visualizar textos UTF-8 de até 256 KiB. Outros formatos precisam ser restaurados. Use o cadeado ao terminar.
4. Clique com o botão direito ou use o menu da linha e escolha **Soltar pasta para o sistema padrão**. A pasta volta ao local original ou a outro destino escolhido. O app não sobrescreve uma pasta existente. Depois de verificar a restauração, remove a cópia cifrada. Para cópias da versão 0.1, selecione o destino manualmente.
5. Em Esqueci a senha, digite a chave de recuperação e uma nova senha. A chave continua válida. Sem a senha e sem a chave, não há recuperação. A perda de chaves.v1 também impede o acesso. Para backup, copie o diretório inteiro com o aplicativo fechado. Versões anteriores do cabeçalho continuam válidas com a senha anterior.

## Integração opcional com o Arquivos do GNOME

Para a versão Python local, feche o ValtSnap e execute na raiz do projeto.

```sh
install -d ~/.local/share/valtsnap ~/.local/share/nautilus/scripts
install -m 644 src/main.py src/vault.py src/valtsnap.svg ~/.local/share/valtsnap/
install -m 755 nautilus/send.py "$HOME/.local/share/nautilus/scripts/Enviar para o ValtSnap"
```

Clique com o botão direito em uma única pasta local e escolha **Scripts → Enviar para o ValtSnap**. Para adicionar a opção diretamente ao menu, instale a extensão opcional e reinicie o Arquivos quando não houver transferências em andamento.

```sh
sudo apt install python3-nautilus
install -D -m 644 nautilus/valtsnap.py ~/.local/share/nautilus-python/extensions/valtsnap.py
```

Essa integração usa a instalação Python local. A versão Snap continua experimental.

## Escopo e riscos

Arquivos comuns e pastas locais, até 2.000 itens e 64 MiB por arquivo ZIP interno, incluindo metadados. O limite prático dos dados é ligeiramente menor. Links simbólicos e arquivos especiais interrompem a importação. Mantenha a origem estável durante a cópia. Permissões, datas e atributos estendidos não são preservados.

Cada cópia é um ZIP sem compressão em memória, protegido por AES-256-GCM com nonce aleatório. A chave mestra aleatória é protegida por senha via scrypt (N=131072, r=8, p=1) e separadamente pela chave aleatória de recuperação de 256 bits. Biblioteca cryptography. O tamanho, a quantidade e os horários das cópias podem ser observados. Não há proteção contra exclusão, reversão a backups antigos, processos com acesso à sessão, captura de tela ou leitura de memória. O bloqueio não limpa memória, swap ou área de transferência de forma garantida. Não houve auditoria independente.

## Verificar

```sh
PYTHONPATH=src python3 -B -m unittest discover -s tests -v
PYTHONPATH=src python3 -B tests/gui.py
```

O segundo comando precisa de uma sessão GNOME e usa dados temporários. Feche outras instâncias antes do teste.

## Snap experimental

Com Snapcraft e ambiente de compilação configurados, execute `snapcraft` na raiz do projeto. A receita core24 com extensão GNOME e confinamento strict ainda precisa de compilação e testes em máquina descartável. Verifique a conexão home, permissões do diretório do cofre, seletor de pastas, arquivos ocultos, reinício e restauração. O nome na Snap Store não foi reservado.

Referências para desenvolvimento

- https://developer.gnome.org/hig/
- https://snapcraft.io/docs/reference/interfaces/home-interface/
- https://cryptography.io/en/latest/hazmat/primitives/aead/
