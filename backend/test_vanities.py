from backend.vanities import enrich

def test_candidates_preserve_independent_identity():
    rows = enrich([{'sku':'a','seller':'S','name':'30 in. White Freestanding Vanity with Ceramic Top'},
                   {'sku':'b','seller':'S','name':'30 in. Black Freestanding Vanity with Ceramic Top'},
                   {'sku':'c','seller':'S','name':'36 in. Black Freestanding Vanity with Ceramic Top'}])
    assert rows[0]['vanity_attributes']['cabinet_color']['value'] == 'white'
    assert [x['id'] for x in rows[0]['variant_candidates']] == ['b']
    assert rows[0]['variant_candidates'][0]['status'] == 'candidate'
    assert rows[2]['variant_candidates'] == []
    assert rows[0]['vanity_attributes']['cabinet_material'] is None
