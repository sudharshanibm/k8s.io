# s390x CI identities

Use this root separately from the build and conformance stacks. Authenticate
with the IBM provider and COS and set the existing Secrets Manager instance
ID. Verify the backend key in versions.tf before initializing. On an existing
deployment, read the outputs. Never initialize an empty state as a replacement.

The job access group has VPC Editor in the test resource group and Viewer on
that group. The External Secrets service ID has SecretsReader on the selected
instance. Keep operator credentials outside this instance. Review any change
to roles, scopes, existing IDs or rotation settings.

Use the secret_id output for [Prow rendering](../../s390x). Create the reader
service API key outside Terraform and use the
[cluster credential instructions](../../../../kubernetes/README.md#k8s-infra-s390x-prow-build).
Confirm fresh synchronization before retiring a previous version.
