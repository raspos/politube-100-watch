import copy
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch,Mock
import requests
from pipeline import collect_youtube as yt
from pipeline.common import save,load

class CollectorTests(unittest.TestCase):
    def test_empty_successful_upload_sample_removes_previous_video(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);data=root/'data';cid='UC'+'x'*22
            save(data/'raw/videos.json',[{'video_id':'deleted','channel_id':cid}])
            def answer(endpoint,params,timeout):
                response=Mock(status_code=200)
                response.json.return_value={'items':[{'id':cid,'statistics':{},'contentDetails':{'relatedPlaylists':{'uploads':'UU-test'}}}]} if endpoint.endswith('/channels') else {'items':[]}
                return response
            with patch.object(yt,'DATA',data),patch.object(yt,'ROOT',root),patch.object(yt,'channels',return_value=[{'channel_id':cid,'active_status':'active'}]),patch.dict(os.environ,{'YOUTUBE_API_KEY':'SYNTHETIC_TEST_KEY'}),patch('requests.get',side_effect=answer),patch.object(yt,'status'):
                yt.collect()
            self.assertEqual(load(data/'raw/videos.json'),[])
    def test_network_failure_preserves_last_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);data=root/'data'
            original=[{'channel_id':'UC'+'x'*22,'date':'2026-12-04','subscribers':100}]
            save(data/'raw/snapshots.json',original)
            with patch.object(yt,'DATA',data),patch.object(yt,'ROOT',root),patch.object(yt,'channels',return_value=[{'channel_id':'UC'+'x'*22,'active_status':'active'}]),patch.dict(os.environ,{'YOUTUBE_API_KEY':'SYNTHETIC_TEST_KEY'}),patch('requests.get',side_effect=requests.Timeout('test')),patch.object(yt,'status') as status:
                yt.collect()
                self.assertEqual(load(data/'raw/snapshots.json'),original)
                self.assertEqual(status.call_args.args[1],'failed')
                self.assertNotIn('SYNTHETIC_TEST_KEY',str(status.call_args))
    def test_hundred_channels_use_two_batched_calls(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);data=root/'data'
            selected=[{'channel_id':'UC'+str(i).zfill(22),'active_status':'active'} for i in range(100)]
            def answer(endpoint,params,timeout):
                ids=params['id'].split(',');response=Mock(status_code=200)
                response.json.return_value={'items':[{'id':cid,'statistics':{'subscriberCount':'100','viewCount':'1000'}} for cid in ids]}
                return response
            with patch.object(yt,'DATA',data),patch.object(yt,'ROOT',root),patch.object(yt,'channels',return_value=selected),patch.dict(os.environ,{'YOUTUBE_API_KEY':'SYNTHETIC_TEST_KEY'}),patch('requests.get',side_effect=answer) as get,patch.object(yt,'status') as status:
                yt.collect()
                self.assertEqual(get.call_count,2)
                self.assertEqual(len(load(data/'raw/snapshots.json')),100)
                self.assertEqual(status.call_args.args[-2],2)
                # Repeated same-day execution is served from the response cache.
                yt.collect()
                self.assertEqual(get.call_count,2)

if __name__=='__main__':unittest.main()
