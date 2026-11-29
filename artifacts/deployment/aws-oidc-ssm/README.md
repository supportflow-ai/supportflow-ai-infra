
# AWS OIDC + SSM Connectivity Test

## Objective

Verify that GitHub Actions can authenticate to AWS
using OIDC and execute read-only commands on the
SupportFlow EC2 instance through AWS Systems Manager.

## AWS Environment

- AWS Account: 934526323495
- Region: ap-southeast-2
- EC2 Instance: i-0c0162dcfdec31470
- EC2 Name: supportflow-ai-server
- Private IP: 172.31.14.113

## IAM

- GitHub OIDC Provider:
  token.actions.githubusercontent.com

- GitHub Actions Role:
  GitHubActionsSupportFlowDeployRole

- EC2 Instance Role:
  SupportFlowEC2SSMRole

- IAM Policy:
  SupportFlowSSMDeployPolicy

## Test Execution

Workflow:
.github/workflows/ssm-connectivity-test.yml

Authentication:
AWS STS AssumeRoleWithWebIdentity

SSM Document:
AWS-RunShellScript

Commands:
- whoami
- hostname
- uname -a

## Result

Status: PASS

Command ID:
16091247-eb4b-4da1-8956-08c4b0fcc232

Observed output:

root
ip-172-31-14-113
Linux ip-172-31-14-113 7.0.0-1016-aws

## Security Scope

- No static AWS access keys.
- No application deployment.
- No Docker modification.
- No database migration.
- No application data modification.
- Commands are read-only system information checks.

## Conclusion

GitHub Actions successfully authenticated to AWS
using OIDC, sent a command through AWS Systems Manager,
and received successful execution output from EC2.

This evidence confirms connectivity only.
It does not establish production deployment readiness.
