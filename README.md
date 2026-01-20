# 🚀 Trabalho Prático 2 – Comunicações por Computador (2025/26)

**Universidade do Minho – Licenciatura em Engenharia Informática**

## 📖 Descrição Geral
Este projeto simula uma missão espacial onde uma **Nave-Mãe** coordena **rovers** na superfície de um planeta, comunicando através de:
- **MissionLink (UDP)**: envio e controlo de missões críticas.
- **TelemetryStream (TCP)**: monitorização contínua dos rovers.
- **Observation API (HTTP/WebSocket)**: partilha de estado e telemetria em tempo real com o **Ground Control**.

## 🧩 Estrutura do Projeto
O projeto está dividido em quatro componentes principais:
1. **MissionLink/** – protocolo aplicacional sobre UDP.
2. **TelemetryStream/** – protocolo aplicacional sobre TCP.
3. **ObservationAPI/** – API de observação central.
4. **GroundControl/** – interface de visualização dos dados da missão.

## 🧠 Equipa
| Número mecanográfico |          Nome           |
|----------------------|-------------------------|
|        A106933       | Heitor Araújo Fernandes |
|        A107378       |  Henrique Moura Brito   | 
|        A106874       |   José Pedro Pereira    |

## ⚙️ Setup Inicial
1. Instalar dependências:
   ```bash
      pip install -r requirements.txt
2. Inicializar o core-gui no docker ou em uma máquina virtual
   ```bash
     ./core-gui
3. Criar o chmod para o run_stack e para o stop_stack
   ```bash
      chmod +x run_stack.sh && chmod +x stop_stack.sh
4. Inicializar o terminal
   ```bash
      ./run_stack.sh
  
