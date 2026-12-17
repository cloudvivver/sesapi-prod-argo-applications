import unittest, copy, hashlib
from pathlib import Path
import yaml
import gate
ROOT=Path(__file__).parent
class ApprovedFixture(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        approval = patch.object(gate, 'APPROVED_IMAGES', {'approved/k6@sha256:'+'a'*64})
        approval.start()
        self.addCleanup(approval.stop)


class Controls(ApprovedFixture):
 def fixture(self):
  j=yaml.safe_load((ROOT/'job.yaml').read_text());s=(ROOT/'bench.js').read_text()
  j['spec']['template']['spec']['containers'][0]['image']='approved/k6@sha256:'+'a'*64
  j['metadata']['annotations']['cuidarp.image-approved']='true'
  j['metadata']['annotations']['cuidarp.k6-script-sha256']='sha256:'+hashlib.sha256(s.encode()).hexdigest()
  return j,s
 def test_bundle(self):
  j,s=self.fixture();b=gate.prepare_bundle(j,s,{'K6_MODE':'smoke'},'round1');self.assertTrue(b[0]['immutable']);self.assertEqual(b[0]['data']['bench.js'],s)
 def test_hash(self):
  j,s=self.fixture()
  with self.assertRaises(ValueError):gate.prepare_bundle(j,s+'x',{'K6_MODE':'smoke'},'r')
 def test_namespace(self):
  j,s=self.fixture();j['metadata']['namespace']='production'
  with self.assertRaises(ValueError):gate.prepare_bundle(j,s,{'K6_MODE':'smoke'},'r')
 def test_stop_uid(self):
  with self.assertRaises(ValueError):gate.stop_request({'metadata':{'name':'puma-k6-a','namespace':'saude-homolog','uid':'other','labels':{'cuidarp.round':'r'}}},'puma-k6-a','expected','r')
 def test_stop_precondition(self):
  b=gate.stop_request({'metadata':{'name':'puma-k6-a','namespace':'saude-homolog','uid':'u','labels':{'cuidarp.round':'r'}}},'puma-k6-a','u','r');self.assertEqual(b['preconditions']['uid'],'u')
 def test_http_guards(self):
  s=(ROOT/'bench.js').read_text();self.assertIn("timeout: '30s'",s);self.assertIn('redirects: 0',s);self.assertIn('item.status === 200',s)
 def test_unapproved_image(self):
  j,s=self.fixture();j['metadata']['annotations']['cuidarp.image-approved']='false'
  with self.assertRaises(ValueError):gate.prepare_bundle(j,s,{'K6_MODE':'smoke'},'r')
 def test_bad_digest(self):
  j,s=self.fixture();j['spec']['template']['spec']['containers'][0]['image']='k6@sha256:bad'
  with self.assertRaises(ValueError):gate.prepare_bundle(j,s,{'K6_MODE':'smoke'},'r')
 def test_wrong_destination(self):
  j,s=self.fixture();s=s.replace(gate.AUTHORIZED,'http://wrong/')
  j['metadata']['annotations']['cuidarp.k6-script-sha256']='sha256:'+hashlib.sha256(s.encode()).hexdigest()
  with self.assertRaises(ValueError):gate.prepare_bundle(j,s,{'K6_MODE':'smoke'},'r')
 def test_invalid_rates(self):
  for rate in ['', '0', '-1', 'NaN','inf','abc']:
   j,s=self.fixture()
   with self.subTest(rate=rate),self.assertRaises(ValueError):gate.prepare_bundle(j,s,{'K6_MODE':'benchmark','K6_RATE':rate},'r')
 def test_stop_round_namespace_name(self):
  for key,value in [('namespace','prod'),('name','another'),('uid','x')]:
   j={'metadata':{'name':'puma-k6-a','namespace':'saude-homolog','uid':'u','labels':{'cuidarp.round':'r'}}};j['metadata'][key]=value
   with self.subTest(key=key),self.assertRaises(ValueError):gate.stop_request(j,'puma-k6-a','u','r')
  j={'metadata':{'name':'puma-k6-a','namespace':'saude-homolog','uid':'u','labels':{'cuidarp.round':'other'}}}
  with self.assertRaises(ValueError):gate.stop_request(j,'puma-k6-a','u','r')
if __name__=='__main__':unittest.main()


class MockInterruption(unittest.TestCase):
 def test_transport_delete_and_no_delete_on_mismatch(self):
  from interrupt import interrupt
  from unittest.mock import Mock
  client=Mock()
  client.get_job.return_value={'metadata':{'name':'puma-k6-a','namespace':'saude-homolog','uid':'u','labels':{'cuidarp.round':'r'}}}
  interrupt(client,'puma-k6-a','u','r')
  client.delete_job.assert_called_once_with('saude-homolog','puma-k6-a',{'apiVersion':'v1','kind':'DeleteOptions','propagationPolicy':'Foreground','preconditions':{'uid':'u'}})
  client.reset_mock()
  with self.assertRaises(ValueError):interrupt(client,'puma-k6-a','other','r')
  client.delete_job.assert_not_called()

class AdditionalGuards(ApprovedFixture):
    fixture = Controls.fixture
    def test_image_requires_digest_separator(self):
        job, script = self.fixture()
        job['spec']['template']['spec']['containers'][0]['image'] = 'a' * 64
        with self.assertRaises(ValueError):
            gate.prepare_bundle(job, script, {'K6_MODE': 'smoke'}, 'r')

    def test_fractional_arrival_rate_rejected(self):
        job, script = self.fixture()
        with self.assertRaises(ValueError):
            gate.prepare_bundle(job, script, {'K6_MODE': 'benchmark', 'K6_RATE': '0.5'}, 'r')

    def test_unlisted_environment_rejected(self):
        job, script = self.fixture()
        with self.assertRaises(ValueError):
            gate.prepare_bundle(job, script, {'K6_MODE': 'smoke', 'HTTP_PROXY': 'proxy'}, 'r')

    def test_executable_override_rejected(self):
        job, script = self.fixture()
        job['spec']['template']['spec']['containers'][0]['command'] = ['/bin/sh', '-c']
        with self.assertRaises(ValueError):
            gate.prepare_bundle(job, script, {'K6_MODE': 'smoke'}, 'r')

    def test_extra_container_rejected(self):
        job, script = self.fixture()
        job['spec']['template']['spec']['containers'].append(copy.deepcopy(job['spec']['template']['spec']['containers'][0]))
        with self.assertRaises(ValueError):
            gate.prepare_bundle(job, script, {'K6_MODE': 'smoke'}, 'r')

    def test_repeated_preparation_does_not_duplicate_mounts(self):
        job, script = self.fixture()
        bundle = gate.prepare_bundle(job, script, {'K6_MODE': 'smoke'}, 'r')
        with self.assertRaises(ValueError):
            gate.prepare_bundle(bundle[1], script, {'K6_MODE': 'smoke'}, 'r')

    def test_config_hash_mount_and_round_match(self):
        job, script = self.fixture()
        bundle = gate.prepare_bundle(job, script, {'K6_MODE': 'smoke'}, 'r')
        cfg, prepared = bundle
        pod = prepared['spec']['template']
        self.assertEqual(pod['metadata']['labels']['cuidarp.round'], 'r')
        self.assertEqual(hashlib.sha256(cfg['data']['bench.js'].encode()).hexdigest(), prepared['metadata']['annotations']['cuidarp.k6-script-sha256'].split(':', 1)[1])
        volume = next(v for v in pod['spec']['volumes'] if v['name'] == 'script')
        self.assertEqual(volume['configMap']['name'], cfg['metadata']['name'])
        mount = next(v for v in pod['spec']['containers'][0]['volumeMounts'] if v['name'] == 'script')
        self.assertTrue(mount['readOnly'])

class WaveFour(unittest.TestCase):
    fixture = Controls.fixture

    def test_self_approval_rejected(self):
        j, s = self.fixture()
        with self.assertRaises(ValueError):
            gate.prepare_bundle(j,s,{'K6_MODE':'smoke'},'r')

    def test_no_mutations_or_unapproved_load(self):
        from unittest.mock import patch
        j,s = self.fixture()
        image = j['spec']['template']['spec']['containers'][0]['image']
        with patch.object(gate,'APPROVED_IMAGES',{image},create=True):
            for env,ro in [({'K6_MODE':'smoke'},'r-'),
                           ({'K6_MODE':'benchmark','K6_RATE':'99'},'r'),
                           ({'K6_MODE':'smoke','BENCH_DURATION':'9000s'},'r')]:
                with self.subTest(env=env), self.assertRaises(ValueError):
                    gate.prepare_bundle(j,s,env,ro)
            j['spec']['template']['spec']['containers'][0]['envFrom']=[{}]
            with self.assertRaises(ValueError):
                gate.prepare_bundle(j,s,{'K6_MODE':'smoke'},'r')

    def test_rate_uses_observed_phase(self):
        self.assertEqual(gate.measured_rates(20,19,1000,21000), (1,0.95))
        with self.assertRaises(ValueError):
            gate.measured_rates(20,19,1000,1000)

    def test_exact_budget(self):
        from unittest.mock import patch
        j,s = self.fixture()
        image = j['spec']['template']['spec']['containers'][0]['image']
        env = {'K6_MODE':'benchmark','K6_RATE':'1'}
        grant = ('b',image,'benchmark','health','1','60s','30s')
        with patch.object(gate,'APPROVED_IMAGES',{image}), patch.object(gate,'APPROVED_LOAD',{grant}):
            self.assertEqual(len(gate.prepare_bundle(j,s,env,'b')),2)
            with self.assertRaises(ValueError):
                gate.prepare_bundle(j,s,dict(env,K6_RATE='2'),'b')
            with self.assertRaises(ValueError):
                gate.prepare_bundle(j,s,env,'c')
