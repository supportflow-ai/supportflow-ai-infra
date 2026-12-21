from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[2]


class CIWorkflowSecurityTests(unittest.TestCase):
    def setUp(self):
        self.workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")

    def test_disposable_smoke_receives_r2_ci_credentials(self):
        smoke = self.workflow.split("  smoke:\n", 1)[1].split("\n  r2-live-smoke:", 1)[0]
        env = smoke.split("    env:\n", 1)[1].split("\n    steps:", 1)[0]

        for setting in (
            "R2_ENDPOINT: ${{ secrets.R2_ENDPOINT }}",
            "R2_ACCESS_KEY_ID: ${{ secrets.R2_ACCESS_KEY_ID }}",
            "R2_SECRET_ACCESS_KEY: ${{ secrets.R2_SECRET_ACCESS_KEY }}",
            "R2_BUCKET: ${{ vars.R2_CI_BUCKET }}",
        ):
            with self.subTest(setting=setting):
                self.assertIn(setting, env)

    def test_disposable_otp_key_is_masked_before_export(self):
        start = self.workflow.index("- name: Generate disposable CI credentials and env file")
        step = self.workflow[start:].split("\n      - name:", 1)[0]

        self.assertIn("::add-mask::", step)
        self.assertLess(step.index("::add-mask::"), step.index("GITHUB_ENV"))


if __name__ == "__main__":
    unittest.main()


class InfraCiGateTests(unittest.TestCase):
    def test_production_dispatch_and_push(self):
        import subprocess
        import textwrap
        flow = Path(".github/workflows/production-deploy.yml").read_text(encoding="utf8")
        step = flow.split("- name: Wait for Infra CI on main",1)[1].split("\n      - uses:",1)[0]
        self.assertNotIn("if:",step.split("script: |")[0])
        code = textwrap.dedent(step.split("script: |",1)[1])
        runner = '''
const context={sha:'wanted',repo:{owner:'owner',repo:'repo'}};
const setTimeout=fn=>fn();
async function check(github,core){
''' + code + '''
}
(async()=>{
for (const [sha,status,conclusion,pass] of [
 ['wanted','completed','success',true], ['wanted','completed','failure',false],
 ['wanted','completed','cancelled',false], ['other','completed','success',false],
 ['wanted','in_progress',null,false], [null,null,null,false]]) {
  let failed=false;
  const listWorkflowRuns=async q=>{
    if(q.workflow_id!=='ci.yml'||q.event!=='push'||q.branch!=='main'||q.head_sha!=='wanted') throw Error('query');
    return {data:{workflow_runs:sha?[{head_sha:sha,status,conclusion}]:[]}};
  };
  await check({rest:{actions:{listWorkflowRuns}}},{info(){},setFailed(){failed=true}});
  if(pass===failed) throw Error('decision');
}
})().catch(err=>{console.error(err);process.exitCode=1});
'''
        subprocess.run(['node','-e',runner],check=True,timeout=20)


class StagingReleaseWorkflowTests(unittest.TestCase):
    def test_build_job_step_ids_are_unique(self):
        import re

        flow = (ROOT / ".github/workflows/staging-release.yml").read_text(encoding="utf-8")
        build_job = flow.split("  build-publish-release:\\n", 1)[1].split(
            "\\n\\n  isolated-smoke:", 1
        )[0]
        step_ids = re.findall(r"^        id: ([A-Za-z0-9_-]+)\\s*$", build_job, re.MULTILINE)

        self.assertEqual(len(step_ids), len(set(step_ids)), "GitHub Actions step IDs must be unique within a job")
