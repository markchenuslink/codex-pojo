"""Acceptance rules for generated listing copy."""
import unittest
from backend import listing_rules as rules

CAB='Storage Furniture'
SOURCE=('Corner bathroom cabinet. Lift-Up Top Compartment with support rod. Adjustable shelf. Double doors. '
        'Freestanding. Anti-tip device included. Material: MDF. Color: White. Overall 31.7 x 22.4 x 33 in. Holds up to 40 lbs.')
GOOD_SUMMARY=('This corner cabinet turns an unused bathroom corner into a tidy place for towels, bottles and daily supplies. '
    'The lift-up top opens to a compartment for small items, and a support rod holds the lid while you reach inside. '
    'Behind the double doors, an adjustable shelf lets you change the spacing for tall bottles or folded linens. '
    'The MDF frame has a clean white finish that works with many bathroom styles. '
    'An anti-tip device is included, so follow the manual and secure the cabinet to the wall. '
    'Measure the corner before ordering because the cabinet is 31.7 in. wide and 33 in. tall.')


def levels(issues,key):
    return {level for level,_ in issues.get(key,[])}


class RulesTest(unittest.TestCase):
    def one(self,key,text,**kw):
        options=dict(evidence=SOURCE,color='White',dims=[31.7,22.4,33]);options.update(kw)
        return rules.check({key:text},CAB,**options)

    def test_wrong_opening_direction_is_blocked(self):
        bad=self.one('title','31.7 in. Corner Bathroom Cabinet with Drop-Front Compartment, White')
        self.assertIn('开合方向',rules.text_of(bad['title']))
        self.assertIn('block',levels(self.one('bullet1','Top: The top panel folds down for quick access.'),'bullet1'))
        self.assertEqual(self.one('title','31.7 in. Corner Bathroom Cabinet with Lift-Up Top, Adjustable Shelf and Double Doors, White'),{})

    def test_no_anchor_claims_are_blocked_in_any_wording(self):
        for text in ('Freestanding design requires no wall mounting or anchoring for flexible placement',
                     'Freestanding cabinet with no wall anchors needed','Stands alone without wall mounting',
                     'No need to anchor the cabinet','It does not require drilling'):
            self.assertIn('block',levels(self.one('bullet1','Fit: '+text),'bullet1'),text)
        self.assertEqual(self.one('bullet1','Safety: Use the included anti-tip device to anchor the cabinet.'),{})

    def test_color_matches_column_in_american_spelling(self):
        for title,color,ok in (('30 in. Cabinet with Doors, Grey Oak','Gray Oak',False),('30 in. Cabinet with Doors, Grey','Gray',False),
                               ('30 in. Cabinet with Doors, Gray Oak','Gray Oak',True),('30 in. Cabinet with Doors, Gray','Grey',True),
                               ('30 in. Cabinet with Doors, Gray','Gray Oak',False)):
            self.assertEqual(not rules.check({'title':title},CAB,color=color),ok,title)
        self.assertEqual(rules.american('Grey Oak, GREY, grey'),'Gray Oak, GRAY, gray')

    def test_title_size_is_front_width(self):
        self.assertIn('高度',rules.text_of(self.one('title','33 in. Corner Cabinet, White')['title']))
        self.assertEqual(rules.check({'title':'56-60 in. W x 76 in. H Sliding Shower Door, Black'},rules.DOOR,color='Black',dims=[60,3,76]),{})
        self.assertIn('block',levels(self.one('title','62 in. H Cabinet, White'),'title'))
        self.assertIn('block',levels(self.one('title','Corner Cabinet 31.7 in., White'),'title'))
        self.assertEqual(levels(self.one('title','40 in. Corner Cabinet, White',evidence=SOURCE+' 40'),'title'),{'reason'})

    def test_highlights_from_row_10(self):
        source='62 in. tall, 12 in. depth, tapered solid wood legs, 2 adjustable shelves, 4 door tiers, single recessed panel door'
        def run(*lines):return rules.check(dict(zip(('h1','h2','h3'),lines)),CAB,source)
        bad=run('Pair a recessed panel door with tapered solid wood legs.','Adjust two shelves and sort toiletries on four door tiers.',
                'Adjustable shelf spacing behind a single door.')
        self.assertIn('重复',rules.text_of(bad['h3']))
        self.assertEqual(run('62 in. tall cabinet with tapered solid wood legs','2 adjustable shelves and 4-tier door storage',
                             'Recessed-panel door and compact 12 in. depth'),{})

    def test_summary_sentences_and_fragments(self):
        self.assertEqual(self.one('summary',GOOD_SUMMARY),{})
        for start in ('Includes an adjustable shelf.','Features double doors.','Ideal for small bathrooms.'):
            text=GOOD_SUMMARY.split('The MDF')[0]+start+' An anti-tip device is included.'
            self.assertIn('残句',rules.text_of(self.one('summary',text)['summary']))
        self.assertEqual(len(rules.sentences('It is 30 in. W x 18 in. D overall. The frame is 30 in. The top fits 2.5 sq. ft. of space.')),3)
        self.assertFalse(rules.fragment('Designed for corners, the cabinet saves floor space.'))

    def test_bullets_need_distinct_labels_and_meaning(self):
        found=rules.check({'bullet1':'Storage: Adjustable shelf changes spacing for tall bottles',
                           'bullet2':'Storage: Double doors keep supplies out of sight',
                           'bullet3':'Shelf: Adjustable shelf spacing changes for taller bottles'},CAB,SOURCE)
        self.assertIn('短标题',rules.text_of(found['bullet2']))
        self.assertIn('含义重复',rules.text_of(found['bullet3']))

    def test_facts(self):
        self.assertEqual(self.one('bullet1','Doors: Soft-close doors',evidence=SOURCE+' soft close hinges'),{})
        for text in ('Doors: Soft-close doors','Build: Waterproof top','Safety: UL listed parts','Load: Supports up to 80 lbs',
                     'Drawers: Three drawers for towels','Frame: Solid wood frame'):
            self.assertIn('reason',levels(self.one('bullet1',text),'bullet1'),text)
        self.assertIn('reason',levels(self.one('bullet1','Build: Waterproof top',evidence=SOURCE+' This is not waterproof.'),'bullet1'))
        self.assertIn('不符',rules.text_of(self.one('bullet1','Drawers: 3 drawers',evidence='3 lights, 2 drawers')['bullet1']))
        self.assertEqual(levels(self.one('h1','100% better storage'),'h1'),{'block','reason'})

    def test_category_and_limits(self):
        self.assertEqual(rules.kind({'_category':'Excel · x','_kind':'Shower Doors'}),rules.DOOR)
        self.assertEqual(rules.kind({'_category':'Excel · x','_kind':'浴室柜'}),rules.VANITY)
        self.assertEqual(rules.kind({'_kind':'Bathroom Vanity Light'}),'Bathroom Vanity Light')
        self.assertEqual((rules.limit('bullet1',rules.DOOR),rules.limit('bullet1',CAB)),(100,110))


if __name__=='__main__':unittest.main()
