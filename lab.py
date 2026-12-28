"""서울 웹 실습. python lab.py run | verify | clean"""
import os, sys, json, ipaddress, urllib.request, subprocess, time, uuid, shutil
from pathlib import Path
from datetime import datetime, timezone
import boto3
from botocore.exceptions import ClientError
import zipfile, re

os.chdir(Path(__file__).resolve().parent)
region='ap-northeast-2'
state=Path('.lab/state.json')
docs=Path('docs')
key=Path('.lab/sshkey')
def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')

def save(**kw):
    data.update(kw)
    tmp=state.with_suffix('.tmp')
    tmp.write_text(json.dumps(data))
    tmp.replace(state)

def tags(*types):
    return [dict(ResourceType=t,Tags=[dict(Key='Project',Value='SeoulWebLab'),
            dict(Key='Run',Value=data['run'])]) for t in types]

def create(name,fn,kind,field,**kw):
    result=fn(TagSpecifications=tags(kind),**kw)
    for part in field.split('.'):
        result=result[part]
    save(**{name:result})
    print(name,result)

def deploy():
    if (docs/'external.txt').exists() or (docs/'ssh.txt').exists() or state.exists() or key.exists() or key.with_suffix('.pub').exists():
        sys.exit('기존 실습 기록 또는 키가 있습니다. 먼저 clean과 백업 여부를 확인하세요.')
    if not all(shutil.which(x) for x in ['ssh','ssh-keygen']):
        sys.exit('OpenSSH가 필요합니다.')

    ip=ipaddress.IPv4Address(urllib.request.urlopen('https://checkip.amazonaws.com',timeout=10).read().decode().strip())
    if not ip.is_global or ip.is_multicast: sys.exit('공인 IP 확인 실패')
    images=ec.describe_images(Owners=['amazon'],Filters=[
        dict(Name='name',Values=['al2023-ami-2023.*-kernel-6.1-x86_64']),
        dict(Name='state',Values=['available']),dict(Name='free-tier-eligible',Values=['true'])])['Images']
    ami=max(images,key=lambda x:x['CreationDate'])
    if not ec.describe_instance_types(InstanceTypes=['t3.micro'])['InstanceTypes'][0]['FreeTierEligible']:
        sys.exit('유형 확인 실패')
    print('서울 / t3.micro 1대 / gp3 8 GiB / 공인 IPv4 / SSH',str(ip)+'/32',ami['ImageId'])
    print('배포 후 외부 GET 검사를 수행하고 즉시 이번 실습 자원과 전용 키를 삭제합니다.')
    if input('무료 범위와 제한된 실습 권한을 확인하고 배포 및 자동 삭제에 동의하면 START > ')!='START': return
    state.parent.mkdir(exist_ok=True)
    save(account=account,run='lab-'+uuid.uuid4().hex[:10])
    key.parent.mkdir(exist_ok=True,mode=0o700)
    subprocess.run(['ssh-keygen','-q','-t','ed25519','-N','','-f',str(key)],check=True)
    create('kp',ec.import_key_pair,'key-pair','KeyPairId',KeyName=data['run'],
           PublicKeyMaterial=key.with_suffix('.pub').read_bytes())
    create('vpc',ec.create_vpc,'vpc','Vpc.VpcId',CidrBlock='10.20.0.0/16')
    v=data['vpc']
    ec.get_waiter('vpc_available').wait(VpcIds=[v])
    create('sub',ec.create_subnet,'subnet','Subnet.SubnetId',VpcId=v,CidrBlock='10.20.1.0/24')
    create('igw',ec.create_internet_gateway,'internet-gateway','InternetGateway.InternetGatewayId')
    ec.attach_internet_gateway(InternetGatewayId=data['igw'],VpcId=v)
    create('rt',ec.create_route_table,'route-table','RouteTable.RouteTableId',VpcId=v)
    ec.create_route(RouteTableId=data['rt'],DestinationCidrBlock='0.0.0.0/0',GatewayId=data['igw'])
    save(assoc=ec.associate_route_table(RouteTableId=data['rt'],SubnetId=data['sub'])['AssociationId'])
    create('sg',ec.create_security_group,'security-group','GroupId',VpcId=v,GroupName=data['run'],Description='HTTP and private SSH source')
    ec.authorize_security_group_ingress(GroupId=data['sg'],IpPermissions=[
        dict(IpProtocol='tcp',FromPort=n,ToPort=n,IpRanges=[dict(CidrIp=c)])
        for n,c in [(80,'0.0.0.0/0'),(22,str(ip)+'/32')]])
    user="""#!/bin/bash
set -eu
dnf install -y nginx
cat > /usr/share/nginx/html/index.html <<'HTML'
"""+Path('web/index.html').read_text(encoding='utf8')+"""
HTML
echo OK > /usr/share/nginx/html/health
restorecon -R /usr/share/nginx/html
nginx -t
systemctl enable --now nginx
"""
    save(launch=True)
    inst=ec.run_instances(ImageId=ami['ImageId'],InstanceType='t3.micro',MinCount=1,MaxCount=1,
        KeyName=data['run'],ClientToken=data['run'],UserData=user,
        MetadataOptions={'HttpTokens':'required'},CreditSpecification={'CpuCredits':'standard'},
        NetworkInterfaces=[dict(DeviceIndex=0,SubnetId=data['sub'],AssociatePublicIpAddress=True,
                                Groups=[data['sg']],DeleteOnTermination=True)],
        BlockDeviceMappings=[dict(DeviceName=ami['RootDeviceName'],Ebs=dict(VolumeType='gp3',
            VolumeSize=8,Encrypted=True,DeleteOnTermination=True))],
        TagSpecifications=tags('instance','volume'))['Instances'][0]
    save(instance=inst['InstanceId'])
    ec.get_waiter('instance_running').wait(InstanceIds=[data['instance']])
    verify()

def verify():
    i=ec.describe_instances(InstanceIds=[data['instance']])['Reservations'][0]['Instances'][0]
    if i['VpcId']!=data['vpc'] or i['State']['Name']!='running': sys.exit('인스턴스 확인 필요')
    host=i['PublicIpAddress']
    save(vol=i['BlockDeviceMappings'][0]['Ebs']['VolumeId'],host=host)
    url='http://'+host
    print(url)
    cmd=['ssh','-i',str(key),'-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','ConnectTimeout=5',
         '-o','StrictHostKeyChecking=accept-new','-o','UserKnownHostsFile=.lab/known_hosts','ec2-user@'+host,
         """set -e
cloud-init status --wait || true
systemctl is-active nginx
for u in http://localhost https://example.com; do
 code=$(curl -4 -sS --max-time 15 -o /dev/null -w '%{http_code}' "$u")
 echo "$u $code"
 test "$code" = 200
done
curl -sS -o /dev/null -w '/heath %{http_code}\\n' http://localhost/heath
curl -fsS http://localhost/health
sudo tail -n 6 /var/log/nginx/access.log | grep '^127.0.0.1 ' || true"""]
    for _ in range(24):
        r=subprocess.run(cmd,capture_output=True,text=True,timeout=300)
        if r.returncode!=255: break
        time.sleep(5)
    print(r.stdout,r.stderr)
    r.check_returncode()
    (docs/'ssh.txt').write_text(now()+'\n'+r.stdout,encoding='utf8')
    external(url)

def external(url):
    client=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for path in ['/', '/health']:
        with client.open(url+path,timeout=15) as response:
            body=response.read(65536)
            if response.status!=200 or response.url!=url+path or (path=='/health' and body.strip()!=b'OK'):
                raise RuntimeError('외부 검증 실패')
    log=f"{now()} | CloudShell | {data['run']}\nGET {url}/health\nHTTP 200 OK\nBody: OK"
    (docs/'external.txt').write_text(log+'\n')
    print(log)
    ssh=(docs/'ssh.txt').read_text()
    block=f"""검증 시각 {now()} · 당시 URL `{url}/health` · HTTP 200 · OK

[외부 요청 기록](docs/external.txt) · CloudShell 결과 화면 캡처를 docs/external.png에 추가합니다.

서버 내부 SSH 검사

```text
{ssh}
```
"""
    update(Path('README.md'),block)
    print('외부 응답 확인. 정리 후 결과를 다시 출력합니다.')

def update(path,block):
    old=path.read_text(encoding='utf8')
    a,b=old.split('<!--start-->')
    path.write_text(a+'<!--start-->\n'+block+'\n<!--end-->'+b.split('<!--end-->')[1],encoding='utf8')

def remove(fn,**kw):
    for n in range(30):
        try:
            fn(**kw)
            return
        except ClientError as e:
            code=e.response['Error']['Code']
            if code.endswith('.NotFound') or code=='Gateway.NotAttached': return
            if code!='DependencyViolation' or n==29: raise
            time.sleep(4)

def clean():
    d=data
    print('정리할 실습',d['run'],d.get('instance',''),d.get('vpc',''))

    filters=[dict(Name='tag:Run',Values=[d['run']]),dict(Name='tag:Project',Values=['SeoulWebLab'])]
    ids=[i['InstanceId'] for g in ec.describe_instances(Filters=filters)['Reservations']
         for i in g['Instances'] if i['State']['Name']!='terminated']
    if ids:
        if ids!=[d.get('instance')]: sys.exit('ID 불일치. Run 태그로 콘솔 확인 필요')
        ec.terminate_instances(InstanceIds=ids)
        ec.get_waiter('instance_terminated').wait(InstanceIds=ids)
    if 'instance' in d:
        found=ec.describe_instances(Filters=[dict(Name='instance-id',Values=[d['instance']])])
        if any(i['State']['Name']!='terminated' for g in found['Reservations'] for i in g['Instances']):
            sys.exit('종료 미확인')
    for _ in range(30):
        if not ec.describe_volumes(Filters=filters)['Volumes']: break
        time.sleep(4)
    else: sys.exit('EBS 잔존. 볼륨 태그 및 연결 상태 확인 필요')
    if 'sg' in d: remove(ec.delete_security_group,GroupId=d['sg'])
    if 'assoc' in d: remove(ec.disassociate_route_table,AssociationId=d['assoc'])
    if 'sub' in d: remove(ec.delete_subnet,SubnetId=d['sub'])
    if 'rt' in d: remove(ec.delete_route_table,RouteTableId=d['rt'])
    if 'igw' in d:
        remove(ec.detach_internet_gateway,InternetGatewayId=d['igw'],VpcId=d['vpc'])
        remove(ec.delete_internet_gateway,InternetGatewayId=d['igw'])
    if 'vpc' in d: remove(ec.delete_vpc,VpcId=d['vpc'])
    if 'kp' in d: remove(ec.delete_key_pair,KeyName=d['run'])
    for fn,name in [(ec.describe_vpcs,'Vpcs'),(ec.describe_internet_gateways,'InternetGateways'),
                    (ec.describe_addresses,'Addresses'),(ec.describe_subnets,'Subnets'),
                    (ec.describe_security_groups,'SecurityGroups'),(ec.describe_route_tables,'RouteTables'),
                    (ec.describe_key_pairs,'KeyPairs'),(ec.describe_network_interfaces,'NetworkInterfaces')]:
        if fn(Filters=filters)[name]: sys.exit(name+' 잔존. 태그로 확인 필요')
    report='IAM role: SeoulWebLabLimited · '+now()+' · '+d['run']+' · 서울 리전\n\n'
    report+='- EC2 종료 또는 미존재, 태그 기준 EBS 0개, EIP 신규 할당 없음(태그 조회 0개)\n'
    report+='- 태그 기준 서브넷, 라우팅 테이블, 보안 그룹, IGW, VPC, 키 페어 0개\n'
    report+='- 추적 ID '+', '.join(str(d[k]) for k in ['instance','vol','igw','vpc'] if k in d)
    update(docs/'cleanup-checklist.md',report)
    for part in [key,key.with_suffix('.pub'),Path('.lab/known_hosts')]:
        part.unlink(missing_ok=True)
    state.rename(state.with_name(d['run']+'.json'))
    print(report,'\n전용 키 정리 완료. Billing은 별도로 확인하세요.')


def export():
    out=Path.home()/('result-'+data['run']+'.zip')
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
        for name in ['README.md','web/index.html','web/health','docs/architecture.png',
                     'docs/troubleshooting.md','docs/cleanup-checklist.md','docs/local.txt',
                     'docs/role.txt','docs/ssh.txt','docs/external.txt','lab.py','access.py','test.py','iam-policy.json']:
            if Path(name).is_file(): z.write(name)
    print('\n===== SEOUL WEB LAB | ap-northeast-2 =====')
    if (docs/'external.txt').exists():
        print((docs/'external.txt').read_text())
    else: print('외부 검증 미완료')
    print((docs/'cleanup-checklist.md').read_text().split('<!--start-->')[1].split('<!--end-->')[0])
    print('Download:',out.name)

if __name__=='__main__':
    os.umask(0o077)
    action=sys.argv[1] if len(sys.argv)==2 else 'check'
    session=boto3.Session(region_name=region)
    who=session.client('sts').get_caller_identity()
    account=who['Account']
    if who['Arn'].endswith(':root') and action not in ['setup','retire']:
        sys.exit('루트 배포 차단. 로그아웃 후 codyssey-lab에서 실행하세요.')
    print('Seoul |',who['Arn'].split(':')[-1])
    import access
    source=session
    try:
        session=access.enter(source,who,action)
    except ClientError as err:
        print(err.operation_name,err.response['Error']['Code'])
        sys.exit('역할 작업 실패. 기본 계정으로 배포하지 않습니다. 기존 자원이 있다면 정리 상태를 확인하세요.')
    if action in ('check','run'):
        proof=now()+' UTC | codyssey-lab -> SeoulWebLabLimited/WebLab | STS GetCallerIdentity OK'
        (docs/'role.txt').write_text(proof+'\n')
        for path in (Path('README.md'),docs/'troubleshooting.md'):
            path.write_text(path.read_text().replace('역할 전환 확인 대기', '역할 전환 확인 완료 · '+proof))
    ec=session.client('ec2')
    data=json.loads(state.read_text()) if state.exists() else {}
    if state.exists():
        if data.get('account')!=account: sys.exit('계정 불일치')
        if action!='clean': sys.exit('이전 자원 추적 중. clean 실행 필요')
        clean()
        export()
        sys.exit()
    if action=='clean': sys.exit('추적 중인 실습 없음. 태그 목록도 확인하세요.')
    if action not in ['run','check']: sys.exit('check | run | clean')
    if list(Path('.lab').glob('lab-*.json')): sys.exit('완료된 폴더입니다. 기존 결과를 보관하세요.')
    try:
        plan=source.client('freetier',region_name='us-east-1').get_account_plan_state()
        print('Plan:',plan.get('accountPlanType'),plan.get('accountPlanStatus'),plan.get('accountPlanRemainingCredits'),plan.get('accountPlanExpirationDate'))
        if plan.get('accountPlanStatus')!='ACTIVE' or plan.get('accountPlanType')!='FREE' or float(plan.get('accountPlanRemainingCredits',{}).get('amount',0))<=0:
            sys.exit('무료 플랜 및 잔액 확인 필요. 배포 중단')
    except (ClientError,AttributeError):
        print('무료 혜택 자동 조회 불가. 권한 있는 담당자의 현재 무료 범위 확인 필요.')
    print('현재 무료 범위 확인이 안 되면 START를 입력하지 마세요.')
    if action=='check': sys.exit('점검만 완료. AWS 자원 생성 없음.')
    try:
        deploy()
    finally:
        if state.exists():
            print('자동 정리 시작. 완료될 때까지 창을 닫지 마세요.')
            try:
                clean()
                export()
            finally:
                if state.exists(): print('정리 미완료! python3 ~/mission.zip clean 재시도. Run:',data.get('run'))
