# ValtSnap

**Aplicativo gratuito e de código aberto para Linux e GNOME.** O ValtSnap é um projeto educacional em Python para estudar como criar uma interface com GTK 4 e libadwaita, criptografar cópias de pastas e empacotar um aplicativo como Snap.

Qualquer pessoa pode usar, estudar, modificar e compartilhar o código sob a [licença MIT](LICENSE). A licença também permite uso comercial. Ao distribuir cópias ou partes substanciais do código, mantenha os avisos de direitos autorais e de licença.

## Versão 0.1.0 • experimental

Use somente dados de teste. Este protótipo cria cópias independentes e não oculta, move, sincroniza ou exclui a pasta de origem. Não o use como único backup.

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
2. Desbloqueie e escolha uma pasta pequena em Documentos. Não selecione a pasta pessoal inteira. O cofre é criado em ~/ValtSnap-Cofre. Esse diretório fica visível e contém dados cifrados.
3. Clique na cópia para consultar os nomes e visualizar textos UTF-8 de até 256 KiB. Use o cadeado para bloquear manualmente quando terminar. Não há bloqueio automático por inatividade.
4. Para testar a restauração, selecione um destino separado do cofre. Uma nova subpasta Restaurado-… conterá arquivos sem criptografia, acessíveis mesmo depois de bloquear. Compare com os originais.
5. Em Esqueci a senha, digite a chave de recuperação e uma nova senha. A chave continua válida. Sem a senha e sem a chave, não há recuperação. A perda de chaves.v1 também impede o acesso. Para backup, copie o diretório inteiro com o aplicativo fechado. Versões anteriores do cabeçalho continuam válidas com a senha anterior.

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
