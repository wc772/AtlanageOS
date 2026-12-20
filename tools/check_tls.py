"""使用专用临时根，验证来宾 TLS；原构建和公开根保持不变。"""
import sys, ssl, shutil, tempfile, threading, socket, secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
import aos, network_check, tls_link, user_images as ui
sys.path.insert(0,str(tls_link.ROOT/'build/tls-tools'))
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization as ser
from cryptography.hazmat.primitives.asymmetric import ec


def issue(host, authority=None, expired=False):
    key=ec.generate_private_key(ec.SECP256R1())
    name=x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME,host)])
    now=datetime.now(timezone.utc)
    cert=(x509.CertificateBuilder().subject_name(name).public_key(key.public_key())
          .issuer_name(authority[0].subject if authority else name).serial_number(x509.random_serial_number())
          .not_valid_before(now-timedelta(days=3)).not_valid_after(now+timedelta(days=-1 if expired else 3))
          .add_extension(x509.BasicConstraints(ca=not authority,path_length=None),True))
    if authority:cert=cert.add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]),False)
    return cert.sign(authority[1] if authority else key,hashes.SHA256()),key


def serve(listener,ctx,token,seen):
    try:
        conn,_=listener.accept()
        with conn,ctx.wrap_socket(conn,server_side=True) as s:
            s.settimeout(10)
            req=s.recv(2048)
            if not req.startswith(b'GET /probe HTTP/1.1'):return
            seen.append(token)
            s.sendall(f'HTTP/1.1 200 OK\r\nContent-Length: {len(token)}\r\nConnection: close\r\n\r\n{token}'.encode())
            s.unwrap().close()
    except (OSError,ssl.SSLError):pass
    finally:listener.close()


def main(source,base):
    ca=issue('AOS temporary test authority')
    for f in source.iterdir():
        if f.is_file() and f.suffix.lower() in ('.efi','.sys','.user','.raw','.map','.pdb','.at'):shutil.copyfile(f,base/f.name)
    tls_link.link(base,None,ca[0].public_bytes(ser.Encoding.DER))
    raw=bytearray((base/'programs.raw').read_bytes());app=(base/'ashell.user').read_bytes()
    slot=ui.PROGRAMS.index('ashell');size=ui.PROGRAM_STRIDE*ui.SECTOR;assert len(app)<=size
    off=ui.SECTOR+size*slot;raw[off:off+size]=app.ljust(size,b'\0')
    ui.ENTRY.pack_into(raw,ui.HEADER.size+slot*ui.ENTRY.size,b'ashell.user',len(app),0)
    (base/'programs.raw').write_bytes(raw)
    network_check.tls_probes=[];network_check.tls_commands=[];seen=[];token='Verified '+secrets.token_hex(5)
    for case,host,issuer in [('read','10.0.2.2',ca),('download','10.0.2.2',ca),('valid','10.0.2.2',ca),('wrong-host','wrong.test',ca),('expired','10.0.2.2',ca),('unknown','10.0.2.2',issue('Other CA'))]:
        cert,key=issue(host,issuer,case=='expired');pem=base/'temp.pem'
        pem.write_bytes(cert.public_bytes(ser.Encoding.PEM)+key.private_bytes(ser.Encoding.PEM,ser.PrivateFormat.PKCS8,ser.NoEncryption()))
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(pem);pem.unlink()
        listener=socket.create_server(('127.0.0.1',0));listener.settimeout(100)
        url='https://10.0.2.2:%d/probe'%listener.getsockname()[1]
        if case=='read':network_check.tls_commands.append(f'https 10.0.2.2 /probe {listener.getsockname()[1]}')
        elif case=='download':network_check.tls_commands.append(f'sfetch 10.0.2.2 /probe {listener.getsockname()[1]} secure.txt')
        else:network_check.tls_probes.append((url,case,token if case=='valid' else 'TLS validation'))
        threading.Thread(target=serve,args=(listener,ctx,token,seen),daemon=True).start()
    network_check.tls_token=token
    sys.argv=['aos.py','check','--from-build',str(base),'--case','network','--timeout','95']
    aos.main()
    if seen!=[token]*3:raise RuntimeError('TLS 请求次数错误')
    print('TLS: valid + hostname + expiry + untrusted OK')

if __name__=='__main__':
    with tempfile.TemporaryDirectory(dir=tls_link.ROOT/'build') as tmp:main(Path(sys.argv[1]),Path(tmp))
