"""Only use role session credentials for lab infrastructure."""
import json, time, sys
from pathlib import Path
import boto3
from botocore.exceptions import ClientError

NAME='SeoulWebLabLimited'
POLICY='SeoulLabEC2'
REGION='ap-northeast-2'
record=Path('.lab/role.json')

def document():
    return json.loads(Path('iam-policy.json').read_text())

def limit():
    actions=sorted({a for row in document()['Statement'] for a in row['Action']})
    doc={'Version':'2012-10-17','Statement':[dict(Effect='Allow',Action=actions,Resource='*',
         Condition={'StringEquals':{'aws:RequestedRegion':REGION}})]}
    value=json.dumps(doc,separators=(',',':'))
    if len(value)>2048: sys.exit('세션 정책 크기 확인 필요')
    return value

def setup(source,account):
    iam=source.client('iam')
    principal=f'arn:aws:iam::{account}:user/codyssey-lab'
    trust={'Version':'2012-10-17','Statement':[dict(Effect='Allow',Principal={'AWS':principal},Action='sts:AssumeRole')]}
    try:
        role=iam.create_role(RoleName=NAME,AssumeRolePolicyDocument=json.dumps(trust),
            Description='Seoul web lab. Only codyssey-lab in this account.',MaxSessionDuration=3600)['Role']
    except ClientError as e:
        if e.response['Error']['Code']=='EntityAlreadyExists':
            sys.exit('기존 역할을 변경하지 않았습니다. 정책 검토 후 check를 실행하세요.')
        raise
    record.parent.mkdir(mode=0o700,exist_ok=True)
    record.write_text(json.dumps(dict(account=account,id=role['RoleId'])))
    try:
        iam.put_role_policy(RoleName=NAME,PolicyName=POLICY,PolicyDocument=json.dumps(document()))
    except ClientError:
        print('역할 정책 연결 실패. 방금 만든 빈 역할 정리 시도')
        iam.delete_role(RoleName=NAME)
        record.unlink()
        raise
    print('역할 생성 완료:',NAME,'| 실습 서버 생성 없음. 이 역할은 정리 후 retire로 삭제하세요.')

def retire(source,account):
    if Path('.lab/state.json').exists() or not record.exists():
        sys.exit('실습 자원 정리 또는 역할 생성 기록 확인 필요')
    saved=json.loads(record.read_text())
    iam=source.client('iam')
    if saved['account']!=account or iam.get_role(RoleName=NAME)['Role']['RoleId']!=saved['id']:
        sys.exit('역할 ID 불일치')
    if iam.list_attached_role_policies(RoleName=NAME)['AttachedPolicies'] or iam.list_role_policies(RoleName=NAME)['PolicyNames']!=[POLICY]:
        sys.exit('역할 정책 변경 감지. 수동 확인 필요')
    if iam.get_role_policy(RoleName=NAME,PolicyName=POLICY)['PolicyDocument']!=document():
        sys.exit('정책 내용 변경 감지')
    iam.delete_role_policy(RoleName=NAME,PolicyName=POLICY)
    iam.delete_role(RoleName=NAME)
    record.unlink()
    print('실습 역할 삭제 완료')

def enter(source,who,action):
    account=who['Account']
    arn=who['Arn']
    if arn.endswith(':root') and action not in ('setup','retire'):
        sys.exit('루트 배포 차단')
    if action in ('setup','retire'):
        if Path('.lab/state.json').exists(): sys.exit('실습 자원부터 정리하세요.')
        if action=='setup':
            if arn.endswith(':root'):
                print('초기 설정 예외 · 무료 플랜 확인 및 실습 역할 준비 전용')
                try:
                    plan=source.client('freetier',region_name='us-east-1').get_account_plan_state()
                except (ClientError,AttributeError):
                    sys.exit('플랜을 확인하지 못해 역할을 만들지 않았습니다.')
                credit=plan.get('accountPlanRemainingCredits') or {}
                print('Plan:',plan.get('accountPlanType'),plan.get('accountPlanStatus'),
                      'Credits:',credit.get('amount'),credit.get('unit'),'Expires:',plan.get('accountPlanExpirationDate'))
                if plan.get('accountPlanType')!='FREE' or plan.get('accountPlanStatus')!='ACTIVE' or float(credit.get('amount') or 0)<=0:
                    sys.exit('활성 무료 플랜과 잔액 확인 필요. 생성 중단')
            source.client('iam').get_user(UserName='codyssey-lab')
            setup(source,account)
            print('로그아웃 후 codyssey-lab에서 python3 ~/mission.zip check')
        else:
            if input('별도 IAM 회수 승인 및 EC2와 네트워크 삭제를 확인한 경우에만 RETIRE 입력 > ')!='RETIRE':
                sys.exit('역할 유지')
            retire(source,account)
        sys.exit()
    if arn!=f'arn:aws:iam::{account}:user/codyssey-lab':
        sys.exit('codyssey-lab에서 실행하세요.')
    resp=source.client('sts').assume_role(RoleArn=f'arn:aws:iam::{account}:role/{NAME}',
            RoleSessionName='WebLab',DurationSeconds=3600,Policy=limit())
    c=resp['Credentials']
    session=boto3.Session(region_name=REGION,aws_access_key_id=c['AccessKeyId'],
        aws_secret_access_key=c['SecretAccessKey'],aws_session_token=c['SessionToken'])
    if session.client('sts').get_caller_identity()['Arn']!=f'arn:aws:sts::{account}:assumed-role/{NAME}/WebLab':
        sys.exit('역할 불일치')
    print('제한 역할 확인:',NAME,'| 서울 | 1시간')
    return session
