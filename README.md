# Cisco Meraki automation to simplify install and operations

## Verificar una configuración de Meraki

Para revisar una instalación, ejecuta el asistente, elige la organización y la red, y selecciona el ajuste. Puedes pulsar Enter para ver el JSON o introducir los campos que esperas encontrar. El modo `verify` usa Python 3.8 o superior y la biblioteca estándar. Define `MERAKI_DASHBOARD_API_KEY` con una cuenta que tenga acceso de lectura a las redes que vas a consultar. En otras regiones, usa la URL de API de Cisco correspondiente en `MERAKI_BASE_URL`.

```sh
python rid_meraki.py verify
python rid_meraki.py verify --list
```

También puedes entrar desde la opción **11** del menú de aprovisionamiento. Ese menú utiliza las dependencias de `requirements.txt`.

| Familia | Ejemplo de consulta | Qué devuelve |
| --- | --- | --- |
| MX | `python rid_meraki.py verify --network N_123 --check mx.vlan --vlan 20` | Configuración de la VLAN 20. Para una red con una sola LAN usa `mx.single-lan`. |
| MS | `python rid_meraki.py verify --serial QXXX-XXXX-XXXX --check ms.port --port 1` | Tipo de puerto, VLAN y otros ajustes del puerto 1. |
| MR | `python rid_meraki.py verify --network N_123 --check mr.ssid --number 0` | Configuración del primer SSID. La numeración empieza en cero. |
| MV | `python rid_meraki.py verify --serial QYYY-YYYY-YYYY --check mv.quality` | Calidad, retención y grabación de audio de la cámara. |

### Comprobar los valores esperados después de un cambio

Copia `verify.example.json`, sustituye los números de serie y ajusta los valores esperados. El ejemplo comprueba una VLAN, un puerto, un SSID y una cámara en una red. Cuando indicas una red junto con un equipo, el verificador confirma que el equipo pertenece a esa red.

```sh
python rid_meraki.py verify --network N_123 --plan verify.example.json
```

Cada entrada del plan requiere `expect`. Dentro de un objeto se comparan únicamente los campos indicados. Para una lista se comprueban su longitud y su orden. Esto permite detectar un cambio en la prioridad de reglas. La comparación respeta los tipos JSON. `false`, `"false"` y `null` son valores distintos. Los campos sensibles conocidos se ocultan al consultar e intentar verificarlos produce un error.

Para un cambio puntual, en Bash puedes pasar el JSON directamente. En Windows PowerShell clásico, el archivo de plan evita los problemas de comillas al pasar JSON en la línea de comandos.

```sh
python rid_meraki.py verify --network N_123 --check mr.ssid --number 0 --expect '{"enabled":true}'
```

El comando devuelve `0` si pudo consultar o si todo coincide, `1` si hay diferencias y `2` si alguna comprobación quedó incompleta. Los resultados reflejan la configuración que devuelve Dashboard. Comprobar que un cliente obtiene una dirección de la VLAN, que un AP emite el SSID o que una cámara graba requiere una prueba operativa adicional.

### Consultar un ajuste nuevo de Cisco

Busca la operación GET en el índice de Cisco. Indica el destino con `--org`, `--network` o `--serial` y pasa a `--path` la parte que sigue al identificador. Por ejemplo, para `GET /networks/{networkId}/wireless/settings` ejecuta el siguiente comando.

```sh
python rid_meraki.py verify --network N_123 --path wireless/settings
```

También puedes usar `path` y `expect` en una entrada del plan. La disponibilidad de cada operación depende del producto, la licencia y los permisos. [Índice de la API Dashboard de Cisco Meraki](https://developer.cisco.com/meraki/api-v1/api-index/)

Si una respuesta paginada viene envuelta en un objeto con un campo `items`, el resultado combinado contiene esa lista. Los metadatos de cada página solo se muestran en respuestas de una página.

## Create a virtual enviroment

Linux and pyATS Required
The following instructions are based on Windows WSL2 and Ubuntu however any flavour of Linux will work with possibly slightly different commands.
Confirm Python 3.8.10 is installed


``` bash
     python --version
Python 3.8.10
```

## Create a virtual enviroment

``` bash
    
$ sudo apt install python3-venv
$ python3 -m venv merak
$ source meraki/bin/activate
(meraki)$

```

## Clone the repository

``` bash
git clone https://github.com/Router-ID/rid_meraki.git

cd rid_meraki
```
## Install all dependencies

``` bash
pip install -r requirements.txt
```
## Create enviroment variable

Go to Meraki Dashboard, on the left side select Organization, then API & Webhooks

Once in the new page click on the Overview tab and click Generate API key it will take you to the Personal API keys

Click on Generate API key, copy the key in a sefe location, do not share with anyone. 

Now you are ready to create a new enviroment variable

``` bash
export MERAKI_DASHBOARD_API_KEY='your_API_key'
```

## How to use it

``` bash
(meraki)$ python rid_meraki.py 

```
it will list all organizations you have access to

``` bash
           Organizations           
┏━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━┓
┃ ID      ┃ Name                  ┃
┡━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━┩
│ 467623  │ This_is_a_test        │
└─────────┴───────────────────────┘
Enter the ID of the organization: 

Select an option:
1. Provide all devices in the network
2. Provide all access points
3. Create a new network
4. Bind hardware to a network
5. Default site creation
6. Vlan creation
Enter your choice [1/2/3/4/5/6]: 1

MX68 - XXXX-XXXX-XXXX
MR36 - YYYY-YYYY-YYYY
MR36 - ZZZZ-ZZZZ-ZZZZ

```

## Configuration

For configuration section make sure you update the YAML file with the configuration requirements.
