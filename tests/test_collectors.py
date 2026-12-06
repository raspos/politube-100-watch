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
    def test_repair_only_preserves_other_channels_and_confirms_exhausted_uploads_by_search(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);data=root/'data';cid='UC'+'x'*22;other='UC'+'y'*22;stamp=yt.now()
            save(data/'raw/snapshots.json',[{'channel_id':c,'date':stamp[:10],'collected_at':stamp,'subscribers':100,'views':1000,'videos':n} for c,n in [(cid,50),(other,1)]])
            save(data/'raw/videos.json',[{'video_id':'v'+str(i),'channel_id':cid} for i in range(1,50)]+[{'video_id':'cached','channel_id':other}])
            def answer(endpoint,params,timeout):
                response=Mock(status_code=200)
                if endpoint.endswith('/channels'):
                    self.assertEqual(params['id'],cid)
                    payload={'items':[{'id':cid,'statistics':{'subscriberCount':'100','viewCount':'1000','videoCount':'50'},'contentDetails':{'relatedPlaylists':{'uploads':'UU-test'}}}]}
                elif endpoint.endswith('/playlistItems'):
                    payload={'items':[{'contentDetails':{'videoId':'v'+str(i)}} for i in range(1,50)]}
                elif endpoint.endswith('/search'):
                    payload={'items':[{'id':{'videoId':'v50'}}]}
                else:
                    payload={'items':[{'id':v,'snippet':{'title':'Test','channelId':cid,'publishedAt':'2026-12-06T00:00:00Z'},'statistics':{'viewCount':'10'}} for v in params['id'].split(',')]}
                response.json.return_value=payload;return response
            selected=[{'channel_id':c,'active_status':'active'} for c in [cid,other]]
            with patch.object(yt,'now',return_value=stamp),patch.object(yt,'DATA',data),patch.object(yt,'ROOT',root),patch.object(yt,'channels',return_value=selected),patch.dict(os.environ,{'YOUTUBE_API_KEY':'SYNTHETIC_TEST_KEY'}),patch('requests.Session.get',side_effect=answer),patch.object(yt,'status'):
                yt.collect(repair_only=True)
            videos=load(data/'raw/videos.json');meta=load(data/'processed/youtube_collection.json')
            self.assertEqual(sum(v['channel_id']==cid for v in videos),50)
            self.assertTrue(any(v['video_id']=='cached' for v in videos))
            self.assertEqual(meta['channels_requested_this_run'],1)
            self.assertEqual(meta['channels_returned'],2)
            self.assertEqual(meta['quota_buckets_requested'],{'general':4,'search':1})
    def test_unavailable_upload_is_replaced_from_next_page(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);data=root/'data';cid='UC'+'x'*22
            def answer(endpoint,params,timeout):
                response=Mock(status_code=200)
                if endpoint.endswith('/channels'):
                    payload={'items':[{'id':cid,'statistics':{'subscriberCount':'100','viewCount':'1000','videoCount':'100'},'contentDetails':{'relatedPlaylists':{'uploads':'UU-test'}}}]}
                elif endpoint.endswith('/playlistItems'):
                    ids=['v50'] if params.get('pageToken') else ['gone']+['v'+str(i) for i in range(1,50)]
                    payload={'items':[{'contentDetails':{'videoId':v}} for v in ids]}
                    if not params.get('pageToken'):payload['nextPageToken']='next'
                else:
                    payload={'items':[{'id':v,'snippet':{'title':'Test '+v,'publishedAt':'2026-12-06T00:00:00Z'},'statistics':{'viewCount':'10'}} for v in params['id'].split(',') if v!='gone']}
                response.json.return_value=payload;return response
            with patch.object(yt,'DATA',data),patch.object(yt,'ROOT',root),patch.object(yt,'channels',return_value=[{'channel_id':cid,'active_status':'active'}]),patch.dict(os.environ,{'YOUTUBE_API_KEY':'SYNTHETIC_TEST_KEY'}),patch('requests.Session.get',side_effect=answer),patch.object(yt,'status'):
                yt.collect()
            videos=load(data/'raw/videos.json')
            self.assertEqual(len(videos),50)
            self.assertEqual(videos[-1]['video_id'],'v50')
            meta=load(data/'processed/youtube_collection.json')
            self.assertEqual(meta['unavailable_video_items'],1)
            self.assertEqual(meta['unfilled_sample_channels'],[])
            self.assertEqual(meta['requests'],5)
    def test_empty_successful_upload_sample_removes_previous_video(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);data=root/'data';cid='UC'+'x'*22
            save(data/'raw/videos.json',[{'video_id':'deleted','channel_id':cid}])
            def answer(endpoint,params,timeout):
                response=Mock(status_code=200)
                response.json.return_value={'items':[{'id':cid,'statistics':{},'contentDetails':{'relatedPlaylists':{'uploads':'UU-test'}}}]} if endpoint.endswith('/channels') else {'items':[]}
                return response
            with patch.object(yt,'DATA',data),patch.object(yt,'ROOT',root),patch.object(yt,'channels',return_value=[{'channel_id':cid,'active_status':'active'}]),patch.dict(os.environ,{'YOUTUBE_API_KEY':'SYNTHETIC_TEST_KEY'}),patch('requests.Session.get',side_effect=answer),patch.object(yt,'status'):
                yt.collect()
            self.assertEqual(load(data/'raw/videos.json'),[])
    def test_network_failure_preserves_last_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);data=root/'data'
            original=[{'channel_id':'UC'+'x'*22,'date':'2026-12-04','subscribers':100}]
            save(data/'raw/snapshots.json',original)
            with patch.object(yt,'DATA',data),patch.object(yt,'ROOT',root),patch.object(yt,'channels',return_value=[{'channel_id':'UC'+'x'*22,'active_status':'active'}]),patch.dict(os.environ,{'YOUTUBE_API_KEY':'SYNTHETIC_TEST_KEY'}),patch('requests.Session.get',side_effect=requests.Timeout('test')),patch.object(yt,'status') as status:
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
            with patch.object(yt,'DATA',data),patch.object(yt,'ROOT',root),patch.object(yt,'channels',return_value=selected),patch.dict(os.environ,{'YOUTUBE_API_KEY':'SYNTHETIC_TEST_KEY'}),patch('requests.Session.get',side_effect=answer) as get,patch.object(yt,'status') as status:
                yt.collect()
                self.assertEqual(get.call_count,2)
                self.assertEqual(len(load(data/'raw/snapshots.json')),100)
                self.assertEqual(status.call_args.args[-2],2)
                # Repeated same-day execution is served from the response cache.
                yt.collect()
                self.assertEqual(get.call_count,2)

if __name__=='__main__':unittest.main()
