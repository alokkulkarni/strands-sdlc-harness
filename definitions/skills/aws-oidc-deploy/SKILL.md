---
name: aws-oidc-deploy
description: AWS access from the release workflow through GitHub OIDC — one least-privilege role per environment, the trust policy that pins it to its environment, and CDK or Terraform deploy steps. Use as the release manager when a deploy job or its role changes.
---

# AWS deploys through OIDC

No static AWS keys anywhere: no `aws-access-key-id`, no `AWS_ACCESS_KEY_ID` or `AWS_SECRET_ACCESS_KEY` secret. The
workflow policy (`tools/workflow-policy.mjs` in the harness) fails a workflow that has one (SDD 10 §7).

## One role per environment

Each GitHub environment (`dev`, `test`, `staging`, `prod`) holds its own `AWS_ROLE_ARN` variable. Each deploy job
names its environment, asks for `id-token: write` and assumes that role:

```yaml
environment: staging
permissions:
  contents: read
  id-token: write
steps:
  - uses: aws-actions/configure-aws-credentials@<commit> # pinned
    with:
      role-to-assume: ${{ vars.AWS_ROLE_ARN }}
      aws-region: ${{ vars.AWS_REGION || 'eu-west-2' }}
```

The role's trust policy accepts only this repository's token for that environment:

```json
{
  "Effect": "Allow",
  "Principal": { "Federated": "arn:aws:iam::<account>:oidc-provider/token.actions.githubusercontent.com" },
  "Action": "sts:AssumeRoleWithWebIdentity",
  "Condition": {
    "StringEquals": {
      "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
      "token.actions.githubusercontent.com:sub": "repo:<owner>/<repo>:environment:staging"
    }
  }
}
```

- Least privilege: the permissions the deploy needs in that environment's account, nothing for another
  environment. `prod`'s role exists only in the prod account, and only the `prod` environment can assume it.
- No agent ever holds these credentials; only the workflow's deploy jobs do (SDD 08 §4).

## Deploy steps

- CDK: `npx cdk deploy --require-approval never --context env=<environment>` after `cdk synth` in the same job.
- Terraform: `terraform init` with a per-environment backend, `terraform plan -out tfplan`, `terraform apply tfplan`.
- Record what was deployed (run URL, versions, the stack's outputs) in the job summary, where the release manager
  reads it for its deploy record.
