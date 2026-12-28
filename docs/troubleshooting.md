# 실제 AWS 오류 · 역할 생성 거부

| 단계 | 기록 |
|---|---|
| 증상 | 서울 CloudShell에서 codyssey-lab으로 python3 ~/limited.zip setup 실행 시 CreateRole AccessDenied가 출력되었다. |
| 가설 | 네트워크 장애보다 IAM 역할 생성 권한 부족이 유력하다. |
| 검증 | STS에서 사용자 신원을 확인했다. EC2 조회와 VPC 모의 요청은 허용됐지만 실제 IAM CreateRole은 거부됐다. CloudTrail에서 EC2 전체 권한을 연결한 기록은 확인했다. 연결 이력만으로 현재의 모든 권한이나 거부의 세부 원인을 확정할 수는 없다. |
| 조치 | 기존 버전은 루트 실행을 차단했다. 수정 버전은 계정 소유자의 초기 역할 준비와 별도 승인된 역할 회수 경로를 분리한다. 배포는 codyssey-lab에서 제한 역할을 거쳐야 한다. |
| 결과 | 최초 요청은 실패했고 그 요청으로 EC2가 생기지 않았다. 이후 계정 소유자가 초기 역할을 준비하고 codyssey-lab에서 제한 역할로 전환했다. 외부 GET /health가 HTTP 200과 본문 OK를 반환했다. 실제 HTTP 결과는 README의 외부 증빙에서 별도로 확인한다. |
| 재발 방지 | 배포 전 check로 역할 전환을 검사한다. 실패하면 원래 계정 권한으로 재시도하지 않는다. SSH 전체 공개나 사용자 관리자 권한 추가는 하지 않는다. |

![거부와 역할 전환](role.png)

![외부 응답](external.png)

## 장애 보고서 02 · 홈페이지는 열리는데 상태 확인은 실패한다

**범위** PC의 Python 정적 웹 서버에서 실제 재현했다. AWS 장애 기록과 구분한다. 원본은 [local.txt](local.txt)에 있다.

| 단계 | 관찰과 판단 |
|---|---|
| 증상 | 같은 서버에서 GET / 는 200, GET /heath 는 404였다. |
| 가설 | 응답 자체가 왔으므로 이 요청은 웹 서버에 도달했다. 주소 오타 또는 파일 누락을 먼저 의심했다. |
| 검증 | 서버 로그에서 요청 경로와 File not found를 확인했다. web 폴더에 health 파일이 있었고 요청에는 l이 빠져 있었다. 같은 서버와 포트를 유지하고 경로만 바꿨다. |
| 조치 | 요청을 /health 로 수정했다. 보안 그룹 변경은 필요하지 않았다. |
| 결과 | HTTP 200과 본문 OK를 확인했다. |
| 재발 방지 | test.py에서 정상 경로의 코드와 본문을 함께 검사하고 잘못된 경로가 404인지도 검사한다.  |

프로젝트 폴더에서 `python test.py`로 재현한다. 임시 포트는 매번 달라진다. 배포 코드도 SSH를 통해 EC2 내부에서 두 경로를 호출하고 Nginx 접근 로그를 docs/ssh.txt에 기록한다.

## 실제 AWS에서 문제가 생겼을 때

1. SSH만 시간 초과라면 CloudShell의 현재 출발 IPv4와 22번의 /32를 대조한다. 학교나 회사 네트워크의 SSH 차단도 확인한다. Permission denied (publickey)이면 ec2-user와 키를 점검한다.
2. SSH가 된다면 아래 명령을 순서대로 실행한다.

```bash
sudo cloud-init status --long
sudo tail -n 30 /var/log/cloud-init-output.log
systemctl is-active nginx
sudo nginx -t
sudo ss -ltnp
curl -i http://localhost/
curl -i http://localhost/health
curl -I https://example.com
sudo tail -n 15 /var/log/nginx/access.log
sudo tail -n 15 /var/log/nginx/error.log
```

3. 내부도 실패한다면 설치 로그와 80번 수신 상태를 확인한다. 설정 검사 성공 후에만 필요시 sudo systemctl restart nginx를 실행한다. 외부로만 나가지 못하면 DNS, 아웃바운드, 기본 경로와 IGW를 확인한다.
4. 내부 200, 외부 시간 초과라면 현재 공인 IP, 인터넷 게이트웨이 연결, 서브넷에 실제 연결된 라우팅 테이블, 80번 소스, 네트워크 ACL을 확인한다. 로그에 기록이 없다는 사실만으로 원인을 단정하지 않는다.
5. AWS API가 UnauthorizedOperation을 반환하면 호출자 ARN, 거부된 작업명, 리전, 태그 조건, 권한 경계와 조직 정책을 확인한다. 담당자에게 해당 작업에 필요한 권한만 요청한다. 관리자 정책을 붙이지 않는다.
6. 수정을 한 번에 하나씩 적용하고 같은 요청으로 재검사한다. 실습을 중단해도 정리는 즉시 수행한다.

## 서울 CloudShell 사전 점검 기록

codyssey-lab의 GetAccountPlanState, ListAttachedUserPolicies, ListGroupsForUser 호출에서 AccessDenied 계열 오류가 발생했다. 각 오류에 요청 작업을 허용하는 정책이 없다는 메시지가 있었다. 같은 세션에서 EC2 조회는 빈 배열을 반환하고 CreateVpc의 DryRunOperation은 성공 가능성을 알렸다. 작업별로 권한이 다름을 확인했다. 실제 배포에 앞서 계정 담당자가 비용과 정책을 확인할 항목으로 분리했다. 소유자 세션에서 무료 혜택만 별도로 확인했다. 실습 사용자의 조회 권한은 넓히지 않았다.


## 역할 회수가 처음에 중단된 이유

| 단계 | 내용 |
|---|---|
| 증상 | codyssey-lab에서 RETIRE를 입력하자 “실습 자원 정리 또는 역할 생성 기록 확인 필요”가 표시됐다. |
| 가설 | 인프라 정리가 끝나지 않았거나 역할 생성 기록이 현재 사용자 폴더에 없을 수 있다. |
| 검증 | [정리 결과](cleanup.png)에서 대상 서버 종료와 태그별 잔여 수를 확인했다. 역할을 만든 세션과 삭제를 시도한 세션의 사용자가 달랐다. access.py는 .lab/role.json 기록이 없으면 삭제 전에 중단한다. |
| 조치 | 역할을 만든 서울 리전 루트 CloudShell로 돌아가 retire를 실행했다. 프로그램이 저장한 역할 ID와 실제 역할 ID, 연결된 정책을 비교했다. |
| 결과 | 인라인 정책과 전용 역할 삭제가 완료됐다. 기존 IAM 사용자는 삭제하지 않았다. |
| 재발 방지 | 승인된 IAM 관리 환경에서 역할 생성과 회수를 수행하고 그 환경의 생성 기록을 회수 완료 시점까지 보관한다. |

![역할 삭제 증빙](retire.png)
