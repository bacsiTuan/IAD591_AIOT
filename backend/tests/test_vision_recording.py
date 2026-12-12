import asyncio,json
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from app.services.vision import analyze_image,VisionError

class Dump:
    def __init__(self,**kw):self.__dict__.update(kw)
    def model_dump(self,**kw):return dict(self.__dict__)

async def responses_adapter_check():
    response=Dump(status='completed',output_text=json.dumps({'cars':[{'slot':2,'x_center':.37,'plate':'30a66666','confidence':.9}]}),
                  usage=Dump(input_tokens=123,output_tokens=45),model='fixture-resolved',id='fixture-response')
    # SDK model_dump recursively serializes usage.
    response.model_dump=lambda **kw:{'model':response.model,'id':response.id,'usage':response.usage.model_dump()}
    create=AsyncMock(return_value=response);client=SimpleNamespace(responses=SimpleNamespace(create=create))
    slots,raw=await analyze_image(b'original','image/jpeg',model='fixture',layout={'configured':False,'mode':'fixed'},client=client,api_mode='responses',reasoning_effort='medium',max_output_tokens=4096)
    assert slots[1]['plate']=='30A66666' and len(slots)==4
    assert raw['_inference']['usage']=={'input_tokens':123,'output_tokens':45}
    assert raw['_inference']['resolved_model']=='fixture-resolved'
    params=create.call_args.kwargs
    assert params['store'] is False and params['reasoning']=={'effort':'medium'}
    assert params['text']['format']['type']=='json_schema'
    assert params['input'][1]['content'][1]['type']=='input_image'

def test_responses_adapter_uses_product_normalization_and_records_real_usage():
    asyncio.run(responses_adapter_check())

def test_old_slots_prompt_can_be_called_without_running_car_postprocessing():
    async def check():
        schema={'name':'old_slots','strict':True,'schema':{'type':'object','properties':{'slots':{'type':'array'}}}}
        payload={'slots':[{'slot':2,'occupied':True,'plate':'A'}]}
        response=Dump(status='completed',output_text=json.dumps(payload),usage=Dump(input_tokens=1,output_tokens=1),model='fixture',id='r-old')
        response.model_dump=lambda **kw:{'id':'r-old'}
        create=AsyncMock(return_value=response);client=SimpleNamespace(responses=SimpleNamespace(create=create))
        slots,raw=await analyze_image(b'image','image/jpeg',model='fixture',layout={'configured':False,'mode':'fixed'},client=client,
            api_mode='responses',prompt_override={'system':'actual old system','user':'old user','schema':schema},postprocess=False)
        assert slots==[] and raw['slots']==payload['slots']
        assert create.call_args.kwargs['input'][0]['content']=='actual old system'
        assert create.call_args.kwargs['text']['format']['name']=='old_slots'
    asyncio.run(check())
