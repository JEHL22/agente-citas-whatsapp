# Agente de citas por WhatsApp

[![Pruebas](https://github.com/JEHL22/agente-citas-whatsapp/actions/workflows/pruebas.yml/badge.svg)](https://github.com/JEHL22/agente-citas-whatsapp/actions/workflows/pruebas.yml)

Un negocio pequeño pierde citas porque nadie contesta el WhatsApp a tiempo. Este agente responde precios y horarios, agenda, cambia y cancela citas, manda recordatorios y **pasa la conversación a una persona cuando no debe responder él**.

![El agente da un precio, agenda una cita, recibe la confirmación del recordatorio y deriva una pregunta que no sabe responder](docs/demo.gif)

*Simulador incluido, con datos inventados. Aquí responden reglas fijas en vez de IA, para poder probarlo sin claves; el webhook, la agenda y la derivación son los reales.*

> **In English:** WhatsApp booking agent for small businesses, built on Meta's official Cloud API and LLM tool calling.
> It books, moves and cancels appointments, sends reminders, and hands the chat to a human when it should not answer.
> Try it locally with no API keys: `python -m simulador`.

## Instalación

Necesitas Python 3.12. No hacen falta claves.

```bash
git clone https://github.com/JEHL22/agente-citas-whatsapp.git
cd agente-citas-whatsapp
python -m venv .venv
.venv\Scripts\activate          # en Linux o Mac: source .venv/bin/activate
pip install -r requirements-dev.txt
python -m simulador
```

Abre <http://127.0.0.1:8000> y escribe como si fueras el cliente:

1. `¿Tienen espacio el lunes en la tarde?`: elige servicio, hora y nombre, y la cita aparece en la agenda.
2. **Enviar recordatorio de 24 h**: responde con uno de los botones.
3. `¿Aceptan seguro EPS?`: no está en sus datos, así que no inventa y lo deriva.

## Cómo funciona

```mermaid
flowchart TB
    C([Cliente]) -->|mensaje| W[Webhook<br/>valida la firma de Meta]
    W --> R{¿Regla fija?}
    R -->|sí| P([Persona del negocio])
    R -->|no| M[Modelo de IA<br/>con 6 herramientas]
    M <-->|consulta, agenda,<br/>mueve, cancela| A[(Agenda<br/>SQLite o Google Calendar)]
    M -->|no sabe o hay un reclamo| P
    M -->|respuesta| C
    A -->|recordatorio con botones| C
```

- El modelo conversa, pero el código decide: no da dos veces el mismo horario y cada cliente solo toca sus propias citas.
- Todo lo que sabe del negocio sale de [un archivo JSON](negocios/fisio-nube-azul.json). Para otro negocio, se copia y se edita.

![Recordatorio de la cita con los botones Confirmar, Reprogramar y Cancelar](docs/recordatorio.png)

## Cuándo interviene una persona

| Situación | Por qué no responde el bot |
|---|---|
| Pide hablar con alguien | Es su derecho, sin insistirle |
| Señal de alarma ("me falta el aire") | Riesgo de salud: además le indica llamar al 106 |
| Pregunta médica | Le toca a un profesional |
| Reclamo | Necesita criterio y poder de decisión |
| Algo que no está en los datos del negocio | Inventar un precio perjudica a todos |
| La IA falla o se traba | Nadie se queda esperando a un bot caído |

Las dos primeras las detectan [reglas fijas](agente/derivacion.py), antes de llamar a la IA. El caso queda guardado con su motivo, se avisa al encargado y el bot se calla 2 horas en ese chat.

![La pregunta sobre el seguro aparece como caso pendiente para una persona, con su motivo](docs/derivacion.png)

## Tecnologías

Python 3.12 · FastAPI · SQLite · WhatsApp Cloud API (oficial de Meta) · Google Calendar API · pytest. La IA puede ser Gemini, OpenAI, DeepSeek, Groq u OpenRouter: se elige en el `.env`.

## Pruebas

```bash
pytest
```

Son 119, sin red ni claves. Meta, Google Calendar y la IA se prueban con dobles, no contra el servicio real.

## Despliegue

1. En un servidor con HTTPS y disco permanente, instala con `pip install -r requirements.txt`.
2. Copia `.env.example` como `.env` y llena la clave de IA y las variables de Meta. Ese archivo nunca se sube a git.
3. Levanta el servicio:

   ```bash
   uvicorn agente.servidor:app --host 0.0.0.0 --port 8000
   ```

4. En Meta, registra el webhook `https://tu-dominio/webhook` y suscríbelo a `messages`.
5. Programa `python recordatorios.py --enviar` cada 10 o 15 minutos. Necesita las plantillas aprobadas por Meta.

`/salud` indica si falta alguna variable. Para usar Google Calendar: `AGENDA_BACKEND=google`. El simulador es solo para uso local.

## Límites

- Es un proyecto de portafolio, sin resultados de uso con clientes.
- El modo sin IA entiende bastante menos que un modelo real.
- Las reglas fijas buscan frases concretas: no detectan todas las urgencias.
- Solo entiende texto y botones, no audios ni fotos.
- Un proceso y una base de datos por negocio.

## Autor

[@JEHL22](https://github.com/JEHL22). Desarrollado con ayuda de Claude Code.

Negocio, clientes, teléfonos y citas son inventados. Código publicado para consulta; para reutilizarlo, escríbeme. Proyecto no afiliado a WhatsApp ni a Google.
