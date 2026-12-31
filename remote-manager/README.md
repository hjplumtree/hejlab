# Remote Manager

On the Mac that already connects to your devices, run from the `hejlab` root:

```sh
python3 remote-manager/server.py
```

Open [Remote Manager](http://127.0.0.1:8765). The server listens on loopback.
The app saves connection profiles and the latest AI summary in
`~/Library/Application Support/Hejlab Remote Manager/connections.json`.
Set `REMOTE_MANAGER_DATA_DIR` to use a different local data directory.

## SSH and Bluetooth

Add a connection using the same host, port, and username you use with OpenSSH.
**Test SSH** verifies a real, noninteractive SSH login with strict host-key
checking. **Connect** opens the connection in the Mac's SSH URL handler.
On password-authenticated devices, enter your password in Terminal.

Add a Bluetooth address in **Edit → Bluetooth and backup** to check a paired
Bluetooth route after installing the optional [RFCOMM companions](bluetooth/README.md).
The check uses a Bluetooth proxy for SSH and requires a real login.

Open **Info** in the connection list for the machine model, operating system,
uptime, memory, and disk capacity. Remote Manager reads this information over
SSH with the same connection and displays it locally.

## OpenAI and optional summaries

Use **Get an API key** to open the OpenAI Platform key page. Enter the key and
select **Connect API** to check it and load supported summary models for the
account. Pick a model from the list. This check does not generate a response.

An entered key stays in the current browser tab unless you choose to remember it
in macOS Keychain. The manager can also read `OPENAI_API_KEY` from the local server
environment. The **Optional AI summary** reads uptime, root disk usage, and service status
over SSH, sends them to the selected OpenAI model, and saves the result locally.
The summary runs only when requested.

## Earlier dashboard profiles

Import the older dashboard's local JSON file if needed:

```sh
python3 remote-manager/server.py --import-devices path/to/devices.local.json
```
