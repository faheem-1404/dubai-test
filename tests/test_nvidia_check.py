import os
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from scripts import check_nvidia as check


class CheckNvidia(unittest.TestCase):
    def exercise(self, responses, expected_calls, expected_result):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ), patch.object(
            check, "CACHE", Path(tmp)/"model.txt"
        ), patch.object(check,"_get_config",return_value={"has_key":True,"model_assist_enabled":True,"_api_key":"fixture"}), patch.object(
            check.httpx,"get"
        ) as get, patch.object(check,"initial_nvidia_validation") as probe:
            get.return_value.status_code=200
            get.return_value.json.return_value={"data":[{"id":name} for name in list(check.EXCLUDE)+["test/a-instruct","test/b-instruct","test/c-instruct"]]}
            probe.side_effect=[{"phases":{"probe":{"passed":code==200,"http_status":code}}} for code in responses]
            self.assertEqual(check.main(),expected_result)
            self.assertEqual(probe.call_count,expected_calls)
            if expected_result:
                self.assertFalse(check.CACHE.exists())
            else:
                self.assertEqual(check.CACHE.read_text(),"test/b-instruct")

    def test_cache_only_verified_result(self):
        self.exercise([404,200],2,0)

    def test_stop_on_auth(self):
        self.exercise([401],1,1)

    def test_limit_two(self):
        self.exercise([410,404],2,1)
