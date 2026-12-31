# Bluetooth SSH

This optional transport uses RFCOMM to reach the device's existing SSH server.
The SSH host key and normal SSH authentication still apply. Pair the Mac and
device through their Bluetooth controls before using it.

1. On the Mac, build the companion with the macOS developer tools. The data
   directory below is the default. Use the custom directory instead if you
   set `REMOTE_MANAGER_DATA_DIR`.

   ```sh
   data_dir="$HOME/Library/Application Support/Hejlab Remote Manager"
   mkdir -p "$data_dir"
   clang -fobjc-arc -Wall -Wextra -framework Foundation -framework IOBluetooth \
     remote-manager/bluetooth/mac-rfcomm.m -o "$data_dir/bluetooth-rfcomm"
   "$data_dir/bluetooth-rfcomm" controller-address
   ```

2. On the Pi, authorize the paired Mac and run the companion:

   ```sh
   mac_address=MAC_BLUETOOTH_ADDRESS
   bluetoothctl trust "$mac_address"
   python3 pi-serial-ssh.py "$mac_address"
   ```

   The Pi companion uses BlueZ, the Python D-Bus and GLib modules, and
   `/usr/bin/nc` from `netcat-openbsd`. It accepts the selected paired Mac and forwards to the SSH
   server on `127.0.0.1:22`. Keep it running during a test.

3. In the SSH connection's edit form, enter the Pi's Bluetooth address and
   click **Check Bluetooth**. A successful test checks SSH over the RFCOMM
   proxy. The form then offers the verified Bluetooth SSH command.

## Start Bluetooth SSH on the Pi at boot

After **Check Bluetooth** passes, stop the temporary Pi companion. Copy
`pi-serial-ssh.py` and `remote-manager-bluetooth.service` to the Pi, then run
these commands there. Set `mac_address` to the Mac controller address from
step 1. The unit runs as the existing `piadmin` account. If your Pi uses a
different account for the companion, update `User=` in the unit before
installing it.

```sh
mac_address=MAC_BLUETOOTH_ADDRESS
sudo install -Dm0644 pi-serial-ssh.py /usr/local/libexec/remote-manager/pi-serial-ssh.py
sudo install -m 0600 /dev/null /etc/default/remote-manager-bluetooth
printf 'BLUETOOTH_PEER_ADDRESS=%s\n' "$mac_address" | sudo tee /etc/default/remote-manager-bluetooth >/dev/null
sudo install -m 0644 remote-manager-bluetooth.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now remote-manager-bluetooth.service
```

Run **Check Bluetooth** in Remote Manager again after reboot. When the check
passes, **Copy Bluetooth command** gives you the SSH command to run in a
terminal when Wi-Fi is unavailable. Pairing is saved on both devices, and the
Pi can remain undiscoverable after setup.
