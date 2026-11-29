# Networking

The Pi is reachable in two ways: over a direct Ethernet cable, which needs no
other network, and over Wi-Fi.

## Ethernet

`pi-setup.sh` creates the NetworkManager profile `microplotter-eth` on `eth0`
in *shared* mode. The Pi takes the address `10.42.0.1/24` and runs a DHCP
server for the computer at the other end of the cable. The configuration in
`deploy/dnsmasq-shared.conf` stops that DHCP server from announcing a gateway
or DNS server, so the connected computer keeps its own internet connection
(for example over Wi-Fi) while it talks to the Pi.

A computer connected with an Ethernet cable and set to obtain its address
automatically reaches the interface at `http://10.42.0.1` or
`http://microplotter.local`, and SSH at `plotter@10.42.0.1`. This is the
default target of the `make` commands (`PI=microplotter.local`).

The profile takes effect the next time the cable is connected or after a
reboot. Because the Pi answers DHCP requests on `eth0`, the port must not be
connected to a network that has its own DHCP server; `pi-setup.sh
--no-eth-share` skips the profile, and `sudo nmcli con delete microplotter-eth`
removes it.

## Wi-Fi

The Pi joins the Wi-Fi network configured in Raspberry Pi Imager and any
networks added later with NetworkManager. It announces itself over mDNS as
`microplotter.local`; on networks that do not pass mDNS traffic, its address
is shown by `hostname -I` on the Pi.

Saved networks and their priorities (the highest-priority network in range is
joined):

```sh
nmcli -f NAME,TYPE,AUTOCONNECT,AUTOCONNECT-PRIORITY,DEVICE con show
nmcli dev wifi list --rescan yes
```

Adding a WPA2 network with priority 10 (it is used on the next reconnection;
the current connection is not interrupted):

```sh
sudo nmcli con add type wifi ifname wlan0 con-name NAME ssid NAME \
  wifi-sec.key-mgmt wpa-psk wifi-sec.psk 'PASSWORD' connection.autoconnect-priority 10
```

`sudo nmcli con up NAME` switches immediately, which ends an SSH session that
runs over Wi-Fi; `sudo nmcli con delete NAME` removes a network. A command
that starts with a space is not saved in the shell history.

## University of Minnesota networks

| Network | Authentication | Suitability |
| --- | --- | --- |
| UofM-IoT | WPA2 password per registered device | Intended for devices such as the Pi |
| eduroam | 802.1X with a personal Internet ID | Not suitable: requires a personal login on a shared machine |
| UofM-Guest | Open, with a sign-in page | Not suitable: a headless device cannot complete the sign-in page |
| cse-tech | WPA2/WPA3 password | Managed by CSE-IT; use for lab equipment is decided by CSE-IT |

### Registering for UofM-IoT

UofM-IoT admits devices registered by their Wi-Fi MAC address, which is read
on the Pi with `cat /sys/class/net/wlan0/address`. Registration takes place at
<https://z.umn.edu/wifiregistration> (reachable from eduroam or the UMN VPN,
with an Internet ID) under **Devices › Create Device**:

- **MAC address**: the Wi-Fi address of the Pi.
- **Device name**: `microplotter`.
- **Use a unique Wi-Fi password for this device**: selected, so the password
  stored on the Pi grants access for this device only.
- **AirGroup** with **Shared With**: optionally the Internet IDs of the people
  who use the plotter; AirGroup allows eduroam devices to reach registered IoT
  devices.

The device entry then shows its Wi-Fi password. Registrations expire after one
year unless renewed. Departmental registration, which is not tied to one
person's Internet ID, is arranged through CSE-IT
([departmental devices](https://it.umn.edu/services-technologies/self-help-guides/wifi-register-departmental-device)).

### Connecting the Pi

The Pi must present its registered MAC address, which the
`cloned-mac-address permanent` option guarantees. Priority 20 makes the Pi
prefer UofM-IoT over other saved networks when it is in range:

```sh
 sudo nmcli con add type wifi ifname wlan0 con-name UofM-IoT ssid UofM-IoT \
   wifi-sec.key-mgmt wpa-psk wifi-sec.psk 'PASSWORD' \
   802-11-wireless.cloned-mac-address permanent connection.autoconnect-priority 20
```

| NetworkManager message | Meaning |
| --- | --- |
| `The Wi-Fi network could not be found` | UofM-IoT is out of range, or the profile has the wrong security settings (for example no password) |
| `Secrets were required, but not provided` | Wrong password, or the registration is not active yet |

### Addressing

UofM-IoT assigns addresses by DHCP from a large pool with a one-hour lease.
The Pi renews the lease while connected and normally keeps its address, but
may receive a different one after being disconnected for some time. The
reverse DNS name of the address (`infra…uofm-device.wireless.umn.edu`) belongs
to the address, not to the device. A fixed address requires a DHCP reservation
for the Pi's MAC address; reservations and DNS names are managed through the
University's Service Gateway by staff with a management role, so requests go
to CSE-IT (Lind Hall L132, 612-625-0876, <https://cse.umn.edu/cseit/get-help>)
or Technology Help (<https://it.umn.edu/help>).

Whether a computer on eduroam can reach a device on UofM-IoT depends on the
campus firewall and is not documented by the University. With the Pi on
UofM-IoT, the following run from a computer on eduroam show whether it can
(`PI` is the Pi's UofM-IoT address):

```sh
curl -m5 http://$PI/api/health        # web service
ssh -o ConnectTimeout=5 plotter@$PI    # SSH
```

`microplotter.local` does not resolve across the two networks, so the
`make` targets fall back to the campus address set in `PI_FALLBACK` (see
[Development and deployment](./development.md#make-targets)), and the
interface is opened at `http://<address>/`.
