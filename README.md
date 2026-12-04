# RaspCam v0.2.0

Piloto para Raspberry Pi OS Lite de 64 bits (arm64). Descobre câmeras via ONVIF na inicialização e sob demanda, analisa um stream RTSP ativo, importa fotos pelo navegador e gera alertas locais de possível correspondência. O processamento facial é local. O aviso por e-mail é opcional.

## Windows 10/11 de 64 bits

1. Baixe o ZIP portátil na seção **Artifacts** da execução mais recente aprovada em [Windows portátil](https://github.com/thiagozonda1989-stack/raspCamReconhecimentoFacil/actions/workflows/windows.yml) e extraia a pasta inteira. Se o GitHub entregar um ZIP externo com os artefatos, extraia também o ZIP portátil que está dentro.
2. Abra **RaspCam.exe**. O navegador deve abrir em **http://127.0.0.1:8080**. Se não abrir, cole esse endereço no navegador.
3. Entre com usuário **admin** e a senha mostrada na janela do programa. Mantenha essa janela aberta durante o monitoramento.

O pacote inclui Python, OpenCV e os modelos faciais. O Windows usa o backend FFmpeg do OpenCV para o RTSP. Dados e configuração ficam em `%LOCALAPPDATA%/RaspCam`. Para alterar a porta ou configurar o SMTP, feche o programa, edite o `config.json` dessa pasta e abra novamente. Adicione as chaves descritas na seção de e-mail como propriedades JSON. A porta opcional se chama `RASPCAM_PORT`.

## Linux e Raspberry Pi

No Raspberry Pi OS Lite arm64 ou Debian/Ubuntu amd64, entre na pasta do projeto:

```bash
sudo bash install.sh
sudo systemctl status raspcam
sudo cat /etc/raspcam.env
```

O instalador baixa dependências e os modelos, verifica os arquivos ONNX por SHA-256 e inicia o serviço no boot. A senha inicial é gerada na instalação e mantida em reinstalações. O serviço roda com usuário próprio e guarda a base em `/var/lib/raspcam`.

No computador Windows, abra o PowerShell e mantenha a sessão abaixo aberta. Use o usuário e o IP reais do Raspberry:

```powershell
ssh -N -L 8080:127.0.0.1:8080 seu_usuario@IP_DO_RASPBERRY
```

Acesse **http://localhost:8080**. Entre com usuário **admin** e o valor de `RASPCAM_PASSWORD`. O túnel protege a senha e a visualização no trajeto entre o computador e o Raspberry.

## Android

Abra o painel responsivo no navegador do telefone. O processamento roda no Raspberry, Linux ou Windows. Para acessar de outro equipamento, encaminhe o painel local pela VPN/túnel da sua rede ou por um proxy HTTPS autenticado. Use o endereço HTTPS do proxy no Chrome do Android. O serviço ouve somente em loopback por padrão.

## Primeiro teste com voluntários

1. Abra **Configurar câmera**. Use **Buscar câmeras ONVIF** para listar os IPs que responderem. Consulte o caminho RTSP do modelo da câmera e cole a URL completa. Exemplo genérico: `rtsp://usuario:senha@192.168.1.10:554/stream`. Se a senha contiver caracteres reservados da URL, use codificação percentual.
2. Volte ao **Painel** e confira a imagem. O quadro verde marca a área analisada. Para restringir o trecho, ajuste os quatro percentuais em **Configurar câmera**.
3. Abra **Cadastrar pessoas**, informe um nome ou apelido e selecione as fotos de uma pessoa na mesma pasta. A importação mostra quantas fotos entraram e por que cada foto rejeitada falhou.
4. Faça a pessoa passar pela câmera com o rosto visível. Confira horário, câmera e nome candidato no painel. Teste também com um voluntário sem cadastro, com duas pessoas juntas e com a câmera desconectada.
5. Meça o tempo da passagem até o alerta. Ajuste o enquadramento e, depois, o limiar com passagens distintas das fotos de cadastro. Compare falsos alertas, passagens sem alerta e tempo de resposta.

O piloto analisa uma face por vez na área selecionada. Quadros com vários rostos são ignorados. O detector YuNet alinha o rosto por pontos faciais, o SFace gera a referência e a similaridade por cosseno classifica candidatos. São exigidas três observações válidas do mesmo candidato em dois segundos, com continuidade espacial entre caixas consecutivas. O limiar inicial de 0,55 e a margem de 0,07 entre os dois melhores candidatos são parâmetros do piloto. Uma pontuação de similaridade não é uma probabilidade.

## E-mail opcional

Adicione ao arquivo `/etc/raspcam.env` os valores do seu provedor SMTP. Use uma senha de aplicativo quando o provedor exigir.

```ini
SMTP_HOST=smtp.seuprovedor.com
SMTP_PORT=587
SMTP_MODE=starttls
SMTP_USER=conta@exemplo.com
SMTP_PASSWORD=senha_de_aplicativo
SMTP_FROM=conta@exemplo.com
SMTP_TO=alertas@exemplo.com
```

Use `SMTP_MODE=ssl` e porta 465 se o provedor exigir TLS direto. Aplique com `sudo systemctl restart raspcam` e gere uma passagem de teste. O painel acompanha fila, envio e falha após cinco tentativas. A mensagem contém câmera e horário. Um SMTP que aceite uma mensagem antes de uma interrupção pode entregar uma duplicata se houver nova tentativa.

## Operação e dados

- O painel mostra imagem atual e até 50 alertas recentes. O serviço expurga eventos com mais de sete dias.
- As fotos enviadas são processadas em memória e não ficam arquivadas. O SQLite guarda as referências faciais e os alertas. Excluir um cadastro remove suas referências e eventos associados.
- Configure a câmera na rede local e mantenha o painel no túnel SSH. A prévia é ao vivo. A confirmação de um alerta após a pessoa sair do campo de visão pode depender da gravação da própria câmera.
- Revise finalidade, base legal, acesso e retenção antes de implantar biometria no consultório. Use controle de entrada independente com liberação humana.
- Diagnóstico: `sudo journalctl -u raspcam -n 60 --no-pager`. Para alterar o fuso, edite `TZ` em `/etc/raspcam.env`.
- Nenhum GPIO é necessário. O hardware e o desempenho da câmera instalada integram a validação de campo.

## Dependências dos modelos

Modelos distribuídos pelo OpenCV Zoo: YuNet (`face_detection_yunet_2023mar.onnx`, MIT) e SFace (`face_recognition_sface_2021dec.onnx`, Apache 2.0). Os pesos são baixados separadamente e têm hashes fixados em `models.sha256`.

- https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet
- https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface
