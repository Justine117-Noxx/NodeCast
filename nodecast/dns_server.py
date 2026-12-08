import socket
import struct
import threading


def get_local_ip() -> str:
    """Detects the host machine's active LAN IPv4 address without needing internet access."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # Does not send actual packets; used only to inspect OS routing table interface
        sock.connect(("10.255.255.255", 1))
        ip = sock.getsockname()[0]
    except Exception:
        ip = "127.0.0.1"
    finally:
        sock.close()
    return ip


def parse_dns_question(data: bytes):
    """Extracts the queried domain name, QTYPE, QCLASS, and end offset of the question section."""
    if len(data) < 12:
        return None, None, None, None

    idx = 12
    labels = []
    while idx < len(data):
        length = data[idx]
        if length == 0:
            idx += 1
            break
        if (length & 0xC0) == 0xC0:
            idx += 2
            break
        idx += 1
        if idx + length > len(data):
            return None, None, None, None
        labels.append(data[idx : idx + length].decode("utf-8", errors="ignore"))
        idx += length

    if idx + 4 > len(data):
        return None, None, None, None

    qname = ".".join(labels).lower()
    qtype, qclass = struct.unpack("!HH", data[idx : idx + 4])
    return qname, qtype, qclass, idx + 4


def build_dns_response(data: bytes, target_domain: str, host_ip: str) -> bytes:
    """Builds a minimal DNS packet answering only target_domain."""
    qname, qtype, qclass, q_end = parse_dns_question(data)
    if qname is None:
        return b""

    tx_id = data[:2]
    question_bytes = data[12:q_end]

    if qname == target_domain.lower():
        if qtype == 1 and qclass == 1:  # A record (IPv4)
            flags = 0x8580  # Standard response, Authoritative Answer, No Error
            header = tx_id + struct.pack("!HHHHH", flags, 1, 1, 0, 0)
            # Pointer to offset 12 (0xC00C), Type A (1), Class IN (1), TTL 60s, RDLENGTH 4
            answer = struct.pack("!HHHLH", 0xC00C, 1, 1, 60, 4) + socket.inet_aton(host_ip)
            return header + question_bytes + answer
        else:
            # Return NOERROR with 0 answers for AAAA (IPv6) queries so browsers use the A record
            flags = 0x8580
            header = tx_id + struct.pack("!HHHHH", flags, 1, 0, 0, 0)
            return header + question_bytes

    # Refuse all non-NodeCast domains (prevents acting as an open DNS resolver)
    flags = 0x8105  # RCODE 5 = REFUSED
    header = tx_id + struct.pack("!HHHHH", flags, 1, 0, 0, 0)
    return header + question_bytes


def run_dns_server(target_domain: str = "nodecast.local", host_ip: str = None, port: int = 53) -> None:
    """Listens for UDP DNS queries on port 53."""
    if host_ip is None:
        host_ip = get_local_ip()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("0.0.0.0", port))
    print(f"[DNS] Listening on UDP 0.0.0.0:{port} -> {target_domain} = {host_ip}")

    while True:
        try:
            data, client_addr = sock.recvfrom(512)
            response = build_dns_response(data, target_domain, host_ip)
            if response:
                sock.sendto(response, client_addr)
        except Exception as err:
            print(f"[DNS] Packet error: {err}")


def start_dns_thread(target_domain: str = "nodecast.local", host_ip: str = None, port: int = 53):
    """Attempts to start the UDP DNS server in a background thread."""
    if host_ip is None:
        host_ip = get_local_ip()
    try:
        thread = threading.Thread(
            target=run_dns_server,
            args=(target_domain, host_ip, port),
            daemon=True,
        )
        thread.start()
        return True, host_ip
    except PermissionError:
        print("[DNS] WARNING: Port 53 requires Administrator/root privileges. DNS server skipped.")
        return False, host_ip
    except OSError as err:
        print(f"[DNS] WARNING: Could not bind port {port} ({err}). DNS server skipped.")
        return False, host_ip