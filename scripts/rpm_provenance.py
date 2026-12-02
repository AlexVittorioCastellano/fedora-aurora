"""Authenticate native RPMs before signing and verify their recorded GCP producer."""
import json
import subprocess

import updatelib as lib

WORKFLOW = '.github/workflows/rpms.yml'
WORKFLOW_ID = 388336729
GCP_LABEL = 'aurora-gcp-arm64'


def attests(root, commit):
    workflow = lib.git(root, 'show', f'{commit}:{WORKFLOW}')
    return 'actions/attest-build-provenance' in workflow


def gcp_build_invocations(metadata, repository, package, fedora, *, jobs=None, api=None):
    """Return signed invocation URIs mapped to successful, eligible GitHub job IDs."""
    run = metadata.get('id')
    # Every aarch64 recipe of a main build may use the pool. Only its own
    # native job names qualify, never the x86 or heavy (hosted) jobs.
    if (repository != 'aurora-silicon/fedora-aurora'
            or type(run) is not int or run <= 0
            or metadata.get('head_branch') != 'main'
            or metadata.get('workflow_id') != WORKFLOW_ID or metadata.get('path') != WORKFLOW
            or metadata.get('event') not in ('push', 'workflow_dispatch')
            or metadata.get('status') != 'completed' or metadata.get('conclusion') != 'success'
            or (metadata.get('head_repository') or {}).get('full_name') != repository):
        return {}
    if jobs is None:
        fetch = api or lib.gh_api
        # Pages of 100 jobs from re-run attempts can fail with HTTP 502.
        pages = fetch(f'repos/{repository}/actions/runs/{run}/jobs?filter=all&per_page=50', paginate=True)
        jobs = (job for page in pages for job in page['jobs'])
    names = {f'rpm ({fedora}, {package})'}
    if fedora == 44:
        names.add(f'F44 candidate ({package})')
    return {
        f'https://github.com/{repository}/actions/runs/{run}/attempts/{job["run_attempt"]}': job['id']
        for job in jobs
        if job.get('name') in names and job.get('run_id') == run
        and job.get('status') == 'completed' and job.get('conclusion') == 'success'
        and job.get('runner_group_name') == GCP_LABEL and GCP_LABEL in (job.get('labels') or ())
        and type(job.get('run_attempt')) is int and job['run_attempt'] > 0
        and type(job.get('id')) is int and job['id'] > 0
    }


def verify_rpm(rpm, repository, commit, gcp_invocations):
    """Return the attested GCP invocation, or None for a verified hosted RPM."""
    command = ['gh', 'attestation', 'verify', str(rpm), '--repo', repository,
               '--signer-workflow', f'{repository}/{WORKFLOW}', '--source-digest', commit]
    if not gcp_invocations:
        subprocess.run([*command, '--deny-self-hosted-runners'], check=True, stdout=subprocess.DEVNULL)
        return None
    verified = subprocess.check_output([*command, '--source-ref', 'refs/heads/main',
                                        '--signer-digest', commit, '--format', 'json'], text=True)
    for entry in json.loads(verified):
        certificate = entry['verificationResult']['signature']['certificate']
        invocation = certificate.get('runInvocationURI')
        if certificate.get('runnerEnvironment') == 'self-hosted' and invocation in gcp_invocations:
            return invocation
    raise ValueError(f'{rpm.name}: no attestation from the expected Aurora GCP runner job')


def verified_gcp_receipt(receipt, metadata, repository, fedora, *, jobs=None, api=None):
    """Validate GCP evidence in a receipt from an already authenticated Testing snapshot."""
    evidence = receipt.get('gcp_provenance')
    if not isinstance(evidence, dict) or evidence.get('schema') != 1:
        return False
    if evidence.get('source_sha') != metadata.get('head_sha') or evidence.get('run_id') != metadata.get('id'):
        return False
    invocations = gcp_build_invocations(metadata, repository, receipt['package'], fedora, jobs=jobs, api=api)
    artifacts = {item['filename']: item['sha256'] for item in receipt['artifacts']}
    records = evidence.get('rpms')
    if not invocations or not artifacts or not isinstance(records, dict) or records.keys() != artifacts.keys():
        return False
    if not all(
        isinstance(record, dict) and record.get('sha256') == artifacts[name]
        and isinstance(record.get('invocation_uri'), str)
        and record['invocation_uri'] in invocations
        and record.get('job_id') == invocations[record['invocation_uri']]
        for name, record in records.items()
    ):
        return False
    return len({record['invocation_uri'] for record in records.values()}) == 1
