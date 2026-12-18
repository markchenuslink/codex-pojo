import unittest
from unittest.mock import patch,Mock
from fastapi import HTTPException
from backend import listing_copy_ai as ai
import json


class ModelTest(unittest.TestCase):
    def test_no_key(self):
        with patch.object(ai,'key',return_value=None),patch.object(ai.requests,'post') as post:
            with self.assertRaises(HTTPException):
                ai.cloud('gpt-5-mini','rule','test')
            post.assert_not_called()

    def test_structured_response(self):
        values={k:'text '+k for k in ai.ROLES}
        res=Mock(status_code=200)
        res.json.return_value=dict(status='completed',output=[dict(type='reasoning'),
            dict(content=[dict(type='output_text',text=json.dumps(values))])])
        with patch.object(ai,'key',return_value='fake'),patch.object(ai.requests,'post',return_value=res) as post:
            result=ai.cloud('gpt-5-mini','rule','test',ai.schema_for(100,False))
            body=post.call_args.kwargs['json']
            self.assertEqual(result,values)
            self.assertFalse(body['store'])
            self.assertEqual(len(body['text']['format']['schema']['required']),13)

    def test_skill_rules(self):
        self.assertIn('Bath Vanity Cabinet with',ai.rules(ai.VANITY,'A'))
        self.assertIn('Bathroom Vanity Featuring',ai.rules(ai.VANITY,'B'))
        self.assertIn('in.W',ai.rules(ai.DOOR,'A'))
        errors=ai.validate({'title':'x'*121,'h1':'z'*63,'bullet1':'a:'+'b'*99,
                            'bullet2':'Storage: 3 left-side drawers'},100,
                           {'warnings':['Avoid drawer counts entirely']},{})
        self.assertEqual(len(errors),4)
        self.assertIn('抽屉数冲突',errors['bullet2'])
