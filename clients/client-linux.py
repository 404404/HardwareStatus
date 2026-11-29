#!/usr/bin/env python3
# coding: utf-8
# Update by : https://github.com/cppla/ServerStatus, Update date: 20250902
# 版本：1.1.0, 支持Python版本：3.6+
# 支持操作系统： Linux, OSX, FreeBSD, OpenBSD and NetBSD, both 32-bit and 64-bit architectures
# 说明: 默认情况下修改 SERVER 和 USER 即可。

SERVER = ""
USER = ""


PASSWORD = "USER_DEFAULT_PASSWORD"
PORT = 35601
INTERVAL = 1

import socket
import time
import timeit
import re
import os
import sys
import json
import errno
import subprocess
import threading
import platform

from host_collector import HostExtensionCollector, add_extension_payload, collect_client_build
from device_client_config import ClientMode, load_client_selection
from device_client_transport import (
    create_device_v2_runner,
    install_monitor_definitions,
)
from multi_device_contracts import ClientContractError
from unifi_collector import UniFiDomainCollector
from lucky_collector import LuckyCollector
from easytier_collector import EasyTierCollector
from multi_device_contracts import UniFiConfig, UniFiAPIConfig

def _env_str(name, default):
    value = os.getenv(name)
    if value is None or value == "":
        return default
    return value

def _env_int(name, default):
    value = os.getenv(name)
    if value is None or value == "":
        return default
    try:
        return int(value)
    except ValueError:
        return default

# Allow docker env overrides. 优先级：运行程序传递参数 > 用户修改的USER > Docker/系统
SERVER = _env_str("SERVER", SERVER) if SERVER == "" else SERVER
USER = _env_str("SERVERSTATUS_USER", _env_str("USER", USER)) if USER == "" else USER
PASSWORD = _env_str("PASSWORD", PASSWORD)
PORT = _env_int("PORT", PORT)
INTERVAL = _env_int("INTERVAL", INTERVAL)

def parse_cli_args(arguments):
    overrides = {}
    for argument in arguments:
        key, separator, value = argument.partition('=')
        if separator and key in {'SERVER', 'PORT', 'USER', 'PASSWORD', 'INTERVAL'}:
            overrides[key] = value
    return overrides

def get_uptime():
    with open('/proc/uptime', 'r') as f:
        uptime = f.readline().split('.', 2)
        return int(uptime[0])

def get_memory():
    re_parser = re.compile(r'^(?P<key>\S*):\s*(?P<value>\d*)\s*kB')
    result = dict()
    for line in open('/proc/meminfo'):
        match = re_parser.match(line)
        if not match:
            continue
        key, value = match.groups(['key', 'value'])
        result[key] = int(value)
    MemTotal = float(result['MemTotal'])
    MemUsed = MemTotal-float(result['MemFree'])-float(result['Buffers'])-float(result['Cached'])-float(result['SReclaimable'])
    SwapTotal = float(result['SwapTotal'])
    SwapFree = float(result['SwapFree'])
    return int(MemTotal), int(MemUsed), int(SwapTotal), int(SwapFree)

def get_hdd():
    valid_fs = {
        "ext4", "ext3", "ext2", "reiserfs", "jfs", "btrfs", "fuseblk",
        "zfs", "simfs", "ntfs", "fat32", "exfat", "xfs"
    }
    disks = {}
    size = 0
    used = 0
    try:
        with open("/proc/mounts", "r") as f:
            for line in f:
                parts = line.split()
                if len(parts) < 3:
                    continue
                device = parts[0]
                mountpoint = parts[1]
                fstype = parts[2].lower()
                if fstype not in valid_fs or device in disks:
                    continue
                disks[device] = mountpoint
        for mountpoint in disks.values():
            st = os.statvfs(mountpoint)
            total_bytes = st.f_blocks * st.f_frsize
            used_bytes = (st.f_blocks - st.f_bavail) * st.f_frsize
            size += total_bytes
            used += used_bytes
    except Exception:
        pass
    return int(size / 1024 / 1024), int(used / 1024 / 1024)

def get_time():
    with open("/proc/stat", "r") as f:
        time_list = f.readline().split(' ')[2:6]
        for i in range(len(time_list))  :
            time_list[i] = int(time_list[i])
        return time_list

def delta_time():
    x = get_time()
    time.sleep(INTERVAL)
    y = get_time()
    for i in range(len(x)):
        y[i]-=x[i]
    return y

def get_cpu():
    t = delta_time()
    st = sum(t)
    if st == 0:
        st = 1
    result = 100-(t[len(t)-1]*100.00/st)
    return round(result, 1)

def get_cpu_cores():
    try:
        with open('/proc/stat') as f:
            cores = sum(1 for line in f if re.match(r'^cpu\d+\s', line))
        if cores > 0:
            return cores
    except Exception:
        pass
    return os.cpu_count() or 0

def normalize_cpu_model(value):
    return re.sub(r'\s+', ' ', str(value or '')).strip()[:160]

def is_generic_cpu_model(value):
    v = normalize_cpu_model(value).lower().replace('-', '').replace('_', '').replace(' ', '')
    return v in ('', 'unknown', 'x8664', 'amd64', 'i386', 'i686', 'aarch64', 'arm64') or v.startswith('armv')

def get_lscpu_info():
    result = {}
    try:
        output = subprocess.check_output(['lscpu'], stderr=subprocess.DEVNULL, timeout=2).decode(errors='ignore')
        for line in output.splitlines():
            if ':' not in line:
                continue
            key, value = line.split(':', 1)
            key = key.strip().lower()
            value = normalize_cpu_model(value)
            if value and key not in result:
                result[key] = value
    except Exception:
        pass
    return result

def get_cpuinfo_values():
    result = {}
    try:
        with open('/proc/cpuinfo') as f:
            for line in f:
                if ':' not in line:
                    continue
                key, value = line.split(':', 1)
                key = key.strip().lower()
                value = normalize_cpu_model(value)
                if value and key not in result:
                    result[key] = value
    except Exception:
        pass
    return result

def get_cpu_model():
    cpuinfo = get_cpuinfo_values()
    lscpu = get_lscpu_info()
    for value in (
        cpuinfo.get('model name'),
        lscpu.get('model name'),
        cpuinfo.get('hardware'),
        cpuinfo.get('processor'),
        platform.processor(),
    ):
        value = normalize_cpu_model(value)
        if value and not value.isdigit() and not is_generic_cpu_model(value):
            return value
    vendor = normalize_cpu_model(lscpu.get('vendor id') or cpuinfo.get('vendor_id'))
    if vendor:
        return vendor
    return normalize_cpu_model(lscpu.get('architecture') or platform.machine() or platform.processor())

def liuliang():
    NET_IN = 0
    NET_OUT = 0
    with open('/proc/net/dev') as f:
        for line in f.readlines():
            netinfo = re.findall(r'([^\s]+):[\s]{0,}(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)', line)
            if netinfo:
                if netinfo[0][0] == 'lo' or 'tun' in netinfo[0][0] \
                        or 'docker' in netinfo[0][0] or 'veth' in netinfo[0][0] \
                        or 'br-' in netinfo[0][0] or 'vmbr' in netinfo[0][0] \
                        or 'vnet' in netinfo[0][0] or 'kube' in netinfo[0][0] \
                        or netinfo[0][1]=='0' or netinfo[0][9]=='0':
                    continue
                else:
                    NET_IN += int(netinfo[0][1])
                    NET_OUT += int(netinfo[0][9])
    return NET_IN, NET_OUT

def tupd():
    '''
    tcp, udp, process, thread count: for view ddcc attack , then send warning
    :return:
    '''
    s = subprocess.check_output("ss -t|wc -l", shell=True)
    t = int(s[:-1])-1
    s = subprocess.check_output("ss -u|wc -l", shell=True)
    u = int(s[:-1])-1
    s = subprocess.check_output("ps -ef|wc -l", shell=True)
    p = int(s[:-1])-2
    s = subprocess.check_output("ps -eLf|wc -l", shell=True)
    d = int(s[:-1])-2
    return t,u,p,d

def get_network(ip_version):
    if(ip_version == 4):
        HOST = "ipv4.google.com"
    elif(ip_version == 6):
        HOST = "ipv6.google.com"
    try:
        socket.create_connection((HOST, 80), 2).close()
        return True
    except:
        return False

netSpeed = {
    'netrx': 0.0,
    'nettx': 0.0,
    'clock': 0.0,
    'diff': 0.0,
    'avgrx': 0,
    'avgtx': 0
}
diskIO = {
    'read': 0,
    'write': 0
}
monitorServer = {}
monitorServerLock = threading.RLock()

def _net_speed():
    while True:
        with open("/proc/net/dev", "r") as f:
            net_dev = f.readlines()
            avgrx = 0
            avgtx = 0
            for dev in net_dev[2:]:
                dev = dev.split(':')
                if "lo" in dev[0] or "tun" in dev[0] \
                        or "docker" in dev[0] or "veth" in dev[0] \
                        or "br-" in dev[0] or "vmbr" in dev[0] \
                        or "vnet" in dev[0] or "kube" in dev[0]:
                    continue
                dev = dev[1].split()
                avgrx += int(dev[0])
                avgtx += int(dev[8])
            now_clock = time.time()
            netSpeed["diff"] = now_clock - netSpeed["clock"]
            netSpeed["clock"] = now_clock
            netSpeed["netrx"] = int((avgrx - netSpeed["avgrx"]) / netSpeed["diff"])
            netSpeed["nettx"] = int((avgtx - netSpeed["avgtx"]) / netSpeed["diff"])
            netSpeed["avgrx"] = avgrx
            netSpeed["avgtx"] = avgtx
        time.sleep(INTERVAL)

def _disk_io():
    '''
    good luck for opensource! by: cpp.la
    磁盘IO：因为IOPS原因，SSD和HDD、包括RAID卡，ZFS等阵列技术。IO对性能的影响还需要结合自身服务器情况来判断。
    比如我这里是机械硬盘，大量做随机小文件读写，那么很低的读写也就能造成硬盘长时间的等待。
    如果这里做连续性IO，那么普通机械硬盘写入到100Mb/s，那么也能造成硬盘长时间的等待。
    磁盘读写有误差：4k，8k ，https://stackoverflow.com/questions/34413926/psutil-vs-dd-monitoring-disk-i-o
    :return:
    '''
    while True:
        # pre pid snapshot
        snapshot_first = {}
        # next pid snapshot
        snapshot_second = {}
        # read count snapshot
        snapshot_read = 0
        # write count snapshot
        snapshot_write = 0
        # process snapshot
        pid_snapshot = [str(i) for i in os.listdir("/proc") if i.isdigit() is True]
        for pid in pid_snapshot:
            try:
                with open("/proc/{}/io".format(pid)) as f:
                    pid_io = {}
                    for line in f.readlines():
                        if "read_bytes" in line:
                            pid_io["read"] = int(line.split("read_bytes:")[-1].strip())
                        elif "write_bytes" in line and "cancelled_write_bytes" not in line:
                            pid_io["write"] = int(line.split("write_bytes:")[-1].strip())
                    pid_io["name"] = open("/proc/{}/comm".format(pid), "r").read().strip()
                    snapshot_first[pid] = pid_io
            except:
                if pid in snapshot_first:
                    snapshot_first.pop(pid)

        time.sleep(INTERVAL)

        for pid in pid_snapshot:
            try:
                with open("/proc/{}/io".format(pid)) as f:
                    pid_io = {}
                    for line in f.readlines():
                        if "read_bytes" in line:
                            pid_io["read"] = int(line.split("read_bytes:")[-1].strip())
                        elif "write_bytes" in line and "cancelled_write_bytes" not in line:
                            pid_io["write"] = int(line.split("write_bytes:")[-1].strip())
                    pid_io["name"] = open("/proc/{}/comm".format(pid), "r").read().strip()
                    snapshot_second[pid] = pid_io
            except:
                if pid in snapshot_first:
                    snapshot_first.pop(pid)
                if pid in snapshot_second:
                    snapshot_second.pop(pid)

        for k, v in snapshot_first.items():
            if snapshot_first[k]["name"] == snapshot_second[k]["name"] and snapshot_first[k]["name"] != "bash":
                snapshot_read += (snapshot_second[k]["read"] - snapshot_first[k]["read"])
                snapshot_write += (snapshot_second[k]["write"] - snapshot_first[k]["write"])
        diskIO["read"] = snapshot_read
        diskIO["write"] = snapshot_write

def get_realtime_data():
    """Start local throughput and disk-I/O sampling threads."""
    for target in (_net_speed, _disk_io):
        thread = threading.Thread(target=target)
        thread.daemon = True
        thread.start()

def _monitor_thread(name, host, interval, type, generation=None):
    while True:
        if not _monitor_owned(name, generation):
            break
        try:
            # 1) 解析目标 host 与端口
            if type == 'http':
                addr = str(host).replace('http://','')
                addr = addr.split('/',1)[0]
                port = 80
                if ':' in addr and not addr.startswith('['):
                    a, p = addr.rsplit(':',1)
                    if p.isdigit():
                        addr, port = a, int(p)
            elif type == 'https':
                addr = str(host).replace('https://','')
                addr = addr.split('/',1)[0]
                port = 443
                if ':' in addr and not addr.startswith('['):
                    a, p = addr.rsplit(':',1)
                    if p.isdigit():
                        addr, port = a, int(p)
            elif type == 'tcp':
                addr = str(host)
                if addr.startswith('[') and ']' in addr:
                    a = addr[1:addr.index(']')]
                    rest = addr[addr.index(']')+1:]
                    if rest.startswith(':') and rest[1:].isdigit():
                        addr, port = a, int(rest[1:])
                    else:
                        raise Exception('bad tcp target')
                else:
                    a, p = addr.rsplit(':',1)
                    addr, port = a, int(p)
            else:
                time.sleep(interval)
                continue

            # 2) Use the platform resolver for the configured monitor target.
            IP = addr

            # 3) 建连耗时（timeout=1s），ECONNREFUSED 也计入
            try:
                b = timeit.default_timer()
                socket.create_connection((IP, port), timeout=1).close()
                _set_monitor_latency(
                    name,
                    int((timeit.default_timer() - b) * 1000),
                    generation,
                )
            except socket.error as error:
                if getattr(error, 'errno', None) == errno.ECONNREFUSED:
                    _set_monitor_latency(
                        name,
                        int((timeit.default_timer() - b) * 1000),
                        generation,
                    )
                else:
                    _set_monitor_latency(name, 0, generation)
        except Exception:
            _set_monitor_latency(name, 0, generation)
        time.sleep(interval)


def _monitor_owned(name, generation):
    with monitorServerLock:
        monitor = monitorServer.get(name)
        return monitor is not None and (
            generation is None or monitor.get("_generation") == generation
        )


def _set_monitor_latency(name, latency, generation):
    with monitorServerLock:
        monitor = monitorServer.get(name)
        if monitor is not None and (
            generation is None or monitor.get("_generation") == generation
        ):
            monitor["latency"] = latency


def byte_str(object):
    '''
    bytes to str, str to bytes
    :param object:
    :return:
    '''
    if isinstance(object, str):
        return object.encode(encoding="utf-8")
    elif isinstance(object, bytes):
        return bytes.decode(object)
    else:
        print(type(object))


def _device_v2_stats_collector(extension_collector):
    cpu_cores = get_cpu_cores()

    def collect():
        cpu = get_cpu()
        net_in, net_out = liuliang()
        uptime = get_uptime()
        load_1, load_5, load_15 = os.getloadavg()
        memory_total, memory_used, swap_total, swap_free = get_memory()
        hdd_total, hdd_used = get_hdd()
        hdd_total, hdd_used = extension_collector.preferred_disk_usage(hdd_total, hdd_used)
        stats = {
            'uptime': uptime,
            'load_1': load_1,
            'load_5': load_5,
            'load_15': load_15,
            'memory_total': memory_total,
            'memory_used': memory_used,
            'swap_total': swap_total,
            'swap_used': swap_total - swap_free,
            'hdd_total': hdd_total,
            'hdd_used': hdd_used,
            'cpu': cpu,
            'cpu_cores': cpu_cores,
            'cpu_model': extension_collector.cpu_model or "",
            'network_rx': netSpeed.get("netrx"),
            'network_tx': netSpeed.get("nettx"),
            'network_in': net_in,
            'network_out': net_out,
            'io_read': diskIO.get("read"),
            'io_write': diskIO.get("write"),
            'os': extension_collector.host_os,
        }
        stats['tcp'], stats['udp'], stats['process'], stats['thread'] = tupd()
        with monitorServerLock:
            monitor_snapshot = list(monitorServer.items())
        items = []
        for name, monitor in monitor_snapshot:
            try:
                latency = int(monitor.get('latency') or 0)
            except Exception:
                latency = 0
            items.append((str(name), max(0, latency)))
        items.sort(key=lambda item: item[0])
        stats['custom'] = ';'.join(f"{key}={value}" for key, value in items)
        add_extension_payload(stats, extension_collector)
        return stats

    return collect


def _run_device_v2(config, extension_collector):
    def apply_monitors(monitors):
        with monitorServerLock:
            install_monitor_definitions(
                monitorServer,
                monitors,
                thread_target=_monitor_thread,
            )

    runner = create_device_v2_runner(
        config,
        collect_stats=_device_v2_stats_collector(extension_collector),
        apply_monitors=apply_monitors,
    )
    extension_collector.start()
    get_realtime_data()
    runner.run_forever()


def _device_v2_extension_collector(config, arguments):
    smart_devices = None
    if config.smart_devices is not None:
        smart_devices = [
            {"path": device.path, "type": device.type, "label": device.label}
            for device in config.smart_devices
        ]
    filesystem_probes = [
        {"mountpoint": probe.mountpoint, "probe_path": probe.probe_path}
        for probe in config.filesystem_probes
    ]
    unified = config.unified_collectors
    runtime = None
    if unified is not None:
        from client_config_v1 import materialize_unified_collectors
        runtime = materialize_unified_collectors(unified)
    if runtime is None:
        lucky_collector = None
        easytier_collector = None
        unifi_collector = UniFiDomainCollector(config.unifi) if config.unifi is not None else None
        hardware_enabled = filesystem_enabled = docker_enabled = hermes_enabled = True
    else:
        lucky_values = runtime.get("lucky") or {"enabled": False}
        lucky_collector = LuckyCollector(
            enabled=bool(lucky_values.get("enabled")),
            base_url=lucky_values.get("base_url", "https://127.0.0.1:16601"),
            auth_mode=lucky_values.get("auth_mode", "none"),
            token_file=lucky_values.get("token_file"),
            timeout=lucky_values.get("timeout_seconds", 5),
            warning_days=lucky_values.get("warning_days", 30),
            version_check_ttl=lucky_values.get("version_check_ttl", 21600),
            verify_tls=bool(lucky_values.get("verify_tls", True)),
        )
        easy_values = runtime.get("easytier") or {"enabled": False}
        easy_env = {
            "EASYTIER_ENABLED": "true" if easy_values.get("enabled") else "false",
            "EASYTIER_CLI_PATH": easy_values.get("cli_path", "/usr/local/bin/easytier-cli"),
            "EASYTIER_RPC_PORTAL": easy_values.get("rpc_portal", "127.0.0.1:15888"),
            "EASYTIER_TIMEOUT_SECONDS": str(easy_values.get("timeout_seconds", 5)),
            "EASYTIER_INTERVAL_SECONDS": str(easy_values.get("interval_seconds", 30)),
        }
        if easy_values.get("administrative_role") is not None:
            easy_env["EASYTIER_ADMINISTRATIVE_ROLE"] = str(easy_values["administrative_role"])
        easytier_collector = EasyTierCollector(environ=easy_env)
        unifi_values = runtime.get("unifi") or {"enabled": False}
        unifi_collector = None
        if unifi_values.get("enabled"):
            ssh = unifi_values.get("ssh") or {}
            api_values = unifi_values.get("api") or {}
            api_config = None
            if api_values.get("enabled"):
                api_config = UniFiAPIConfig(
                    enabled=True,
                    base_url=api_values["base_url"],
                    api_key_file=api_values["api_key_file"],
                    ca_file=api_values.get("ca_file"),
                    tls_sha256=api_values.get("tls_sha256"),
                    timeout_seconds=api_values.get("timeout_seconds", 5),
                    site_id=api_values.get("site_id"),
                )
            unifi_collector = UniFiDomainCollector(UniFiConfig(
                profile_hint=unifi_values["profile"],
                host=unifi_values["host"],
                port=ssh.get("port", unifi_values["port"]),
                username=ssh.get("username") or "root",
                credential_file=ssh.get("credential_file") or "",
                known_hosts_file=ssh.get("known_hosts_file") or "",
                connect_timeout_seconds=unifi_values.get("connect_timeout_seconds", 10),
                interval_seconds=unifi_values.get("interval_seconds", 60),
                api=api_config,
            ))
        hardware_enabled = bool((unified.get("hardware") or {}).get("enabled"))
        filesystem_enabled = bool((unified.get("filesystem") or {}).get("enabled"))
        docker_enabled = bool((unified.get("docker") or {}).get("enabled"))
        hermes_enabled = bool((unified.get("hermes") or {}).get("enabled"))
    kwargs = dict(
        smart_devices=smart_devices,
        primary_smart_device=config.primary_smart_device,
        filesystem_probes=filesystem_probes,
        client_build=collect_client_build(protocol="device_v2"),
        easytier_args=arguments if runtime is None else (),
        unifi_collector=unifi_collector,
        lucky_collector=lucky_collector,
        easytier_collector=easytier_collector,
        hardware_enabled=hardware_enabled,
        filesystem_enabled=filesystem_enabled,
        docker_enabled=docker_enabled,
        hermes_enabled=hermes_enabled,
        hardware_interval=config.collection_interval_seconds if runtime is not None else None,
    )
    return HostExtensionCollector(**kwargs)


if __name__ == '__main__':
    try:
        client_selection = load_client_selection(sys.argv[1:])
    except ClientContractError as exc:
        code = exc.code if exc.code == "invalid_unifi_profile" else "invalid_device_v2_configuration"
        print("Client configuration error: " + code, file=sys.stderr)
        sys.exit(2)
    if client_selection.mode is ClientMode.DEVICE_V2:
        try:
            _run_device_v2(
                client_selection.device_v2,
                _device_v2_extension_collector(client_selection.device_v2, sys.argv[1:]),
            )
        except ClientContractError as exc:
            code = exc.code if exc.code == "invalid_unifi_profile" else "invalid_device_v2_configuration"
            print("Client configuration error: " + code, file=sys.stderr)
            sys.exit(2)
        sys.exit(0)

    cli_args = parse_cli_args(sys.argv[1:])
    SERVER = cli_args.get('SERVER', SERVER)
    PORT = int(cli_args.get('PORT', PORT))
    USER = cli_args.get('USER', USER)
    PASSWORD = cli_args.get('PASSWORD', PASSWORD)
    INTERVAL = int(cli_args.get('INTERVAL', INTERVAL))
    socket.setdefaulttimeout(30)
    extension_collector = HostExtensionCollector(
        easytier_args=sys.argv[1:], collect_build_metadata=False
    )
    extension_collector.start()
    get_realtime_data()
    while True:
        try:
            print("Connecting...")
            s = socket.create_connection((SERVER, PORT))
            data = byte_str(s.recv(1024))
            if data.find("Authentication required") > -1:
                s.send(byte_str(USER + ':' + PASSWORD + '\n'))
                data = byte_str(s.recv(1024))
                if data.find("Authentication successful") < 0:
                    print(data)
                    raise socket.error
            else:
                print(data)
                raise socket.error

            print(data)
            if data.find("You are connecting via") < 0:
                data = byte_str(s.recv(1024))
                print(data)
                monitorServer.clear()
                for i in data.split('\n'):
                    if "monitor" in i and "type" in i and "{" in i and "}" in i:
                        jdata = json.loads(i[i.find("{"):i.find("}")+1])
                        monitorServer[jdata.get("name")] = {
                            "type": jdata.get("type"),
                            "host": jdata.get("host"),
                            "latency": 0
                        }
                        t = threading.Thread(
                            target=_monitor_thread,
                            kwargs={
                                'name': jdata.get("name"),
                                'host': jdata.get("host"),
                                'interval': jdata.get("interval"),
                                'type': jdata.get("type")
                            }
                        )
                        t.daemon = True
                        t.start()

            timer = 0
            check_ip = 0
            if data.find("IPv4") > -1:
                check_ip = 6
            elif data.find("IPv6") > -1:
                check_ip = 4
            else:
                print(data)
                raise socket.error

            CPUCores = get_cpu_cores()
            CPUModel = extension_collector.cpu_model or ""
            while True:
                CPU = get_cpu()
                NET_IN, NET_OUT = liuliang()
                Uptime = get_uptime()
                Load_1, Load_5, Load_15 = os.getloadavg()
                MemoryTotal, MemoryUsed, SwapTotal, SwapFree = get_memory()
                HDDTotal, HDDUsed = get_hdd()
                array = {}
                if not timer:
                    array['online' + str(check_ip)] = get_network(check_ip)
                    timer = 10
                else:
                    timer -= 1*INTERVAL

                array['uptime'] = Uptime
                array['load_1'] = Load_1
                array['load_5'] = Load_5
                array['load_15'] = Load_15
                array['memory_total'] = MemoryTotal
                array['memory_used'] = MemoryUsed
                array['swap_total'] = SwapTotal
                array['swap_used'] = SwapTotal - SwapFree
                array['hdd_total'] = HDDTotal
                array['hdd_used'] = HDDUsed
                array['cpu'] = CPU
                array['cpu_cores'] = CPUCores
                array['cpu_model'] = CPUModel
                array['network_rx'] = netSpeed.get("netrx")
                array['network_tx'] = netSpeed.get("nettx")
                array['network_in'] = NET_IN
                array['network_out'] = NET_OUT
                array['tcp'], array['udp'], array['process'], array['thread'] = tupd()
                array['io_read'] = diskIO.get("read")
                array['io_write'] = diskIO.get("write")
                array['os'] = extension_collector.host_os
                items = []
                for _n, st in monitorServer.items():
                    key = str(_n)
                    try:
                        ms = int(st.get('latency') or 0)
                    except Exception:
                        ms = 0
                    items.append((key, max(0, ms)))
                # 稳定顺序：按 key 排序
                items.sort(key=lambda x: x[0])
                array['custom'] = ';'.join(f"{k}={v}" for k,v in items)
                add_extension_payload(array, extension_collector)
                s.send(byte_str("update " + json.dumps(array) + "\n"))
        except KeyboardInterrupt:
            raise
        except socket.error:
            monitorServer.clear()
            print("Disconnected...")
            if 's' in locals().keys():
                del s
            time.sleep(3)
        except Exception as e:
            monitorServer.clear()
            print("Caught Exception:", e)
            if 's' in locals().keys():
                del s
            time.sleep(3)
