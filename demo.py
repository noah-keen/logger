"""Generates the sample journal shown in demo mode.

Everything here is invented.  `fill()` is deterministic: the same end date
always produces exactly the same journal, so screenshots and tests repeat.
The person in it works at a small museum, moves twice, takes up some things
and drops others, forgets to write things down, and gets a dog.
"""
import random
from math import cos, pi
from datetime import date, timedelta

SEED = 1977
YEARS = 5

# name → (category, chance per day by years since the start, weekday weights Mon..Sun,
#         (peak month, swing) or None, typical minutes or None, share of entries with a duration)
ACTIVITIES = {
    'Museum':                 ('Work', [(0, .82), (5, .84)], [1.15, 1.15, 1.15, 1.15, 1.05, .22, 0], None, (420, 510), .15),
    'Exhibit install':        ('Work', [(0, .03), (1.4, .16), (1.7, .02), (3.1, .22), (3.4, .02), (4.3, .18), (4.6, .03), (5, .03)], [1, 1, 1, 1, 1, .5, .1], None, (120, 300), .5),
    'Grant writing':          ('Work', [(0, 0), (1.9, 0), (2, .10), (5, .14)], [1, 1, 1, 1, .6, 0, .1], (2, .7), (45, 150), .7),
    'Short stories':          ('Making', [(0, .10), (1.2, .18), (2.3, .12), (3.2, .30), (4, .42), (4.6, .34), (5, .38)], [.8, .9, 1, .9, .6, 1.4, 1.5], (1, .3), (25, 110), .8),
    'Sketching':              ('Making', [(0, .30), (.8, .24), (1.8, .10), (3, .03), (5, .01)], [1, 1, 1, 1, .8, 1.2, 1.4], None, (15, 60), .4),
    'Pottery':                ('Making', [(0, 0), (2.29, 0), (2.3, .10), (3, .16), (4, .20), (5, .22)], [.1, 2.9, .2, .2, .1, 1.8, .4], None, (90, 180), .9),
    'Reading':                ('Learning', [(0, .42), (1, .36), (2, .50), (3, .44), (4, .55), (5, .52)], [1, 1, 1, 1, .8, 1.1, 1.3], (1, .25), (20, 90), .45),
    'Cello practice':         ('Learning', [(0, 0), (.6, 0), (.62, .35), (1.5, .44), (2.2, .34), (3, .22), (4, .27), (5, .25)], [1.1, 1, 1.2, 1, .7, .8, .9], None, (20, 60), .9),
    'Portuguese':             ('Learning', [(0, 0), (2.5, 0), (2.55, .55), (3.15, .6), (3.3, .12), (3.8, .02), (5, .02)], [1.1, 1.1, 1.1, 1.1, 1, .8, .8], None, (10, 25), .8),
    'Running':                ('Movement', [(0, .16), (1, .20), (2, .22), (3, .30), (3.5, .52), (3.8, .50), (3.9, .10), (4.2, .24), (5, .27)], [.7, 1.2, .8, 1.2, .5, 1.1, 1.7], (7, .35), (25, 75), .9),
    'Climbing':               ('Movement', [(0, .14), (.7, .26), (1.7, .20), (2.1, .05), (2.6, 0), (5, 0)], [.6, .3, 2.2, .3, .3, 1.8, .6], None, (75, 150), .7),
    'Swimming':               ('Movement', [(0, .03), (5, .08)], [1, 1, 1, 1, 1, 1, 1], (7, .95), (25, 50), .6),
    'Yoga':                   ('Movement', [(0, .04), (2, .10), (4, .06), (5, .12)], [1.6, .8, 1, .8, 1, .6, 1.2], None, (20, 60), .8),
    'Long hike':              ('Movement', [(0, .04), (5, .06)], [0, 0, 0, 0, .1, 3.2, 3], (9, .8), (150, 380), .8),
    'Dog walk':               ('Home', [(0, 0), (3.29, 0), (3.3, .9), (5, .93)], [1] * 7, None, (20, 55), .12),
    'Baked bread':            ('Home', [(0, .05), (.9, .10), (2, .05), (4, .08), (5, .07)], [.2, .2, .2, .3, .5, 1.9, 3], (12, .5), None, 0),
    'Cooked something new':   ('Home', [(0, .10), (5, .13)], [.8, .7, .9, .7, .8, 1.3, 1.5], None, None, 0),
    'Garden':                 ('Home', [(0, 0), (2.2, 0), (2.3, .22), (5, .30)], [.6, .6, .7, .6, .7, 1.8, 1.9], (6, .98), (20, 120), .4),
    'Fixed something':        ('Home', [(0, .03), (2.3, .11), (2.9, .10), (3.4, .04), (5, .05)], [.6, .6, .6, .6, .7, 2, 1.7], None, (20, 180), .3),
    'Crossword':              ('Play', [(0, .20), (1, .36), (2.5, .46), (5, .5)], [1, 1, 1, 1, 1, 1.1, 1.2], None, (8, 30), .2),
    'Video games':            ('Play', [(0, .30), (1, .22), (2, .14), (3, .12), (4, .15), (5, .12)], [.7, .7, .8, .8, 1.4, 1.4, 1.1], (12, .65), (40, 160), .5),
    'Board game night':       ('Play', [(0, .06), (1, .13), (2, .10), (2.4, .02), (3, .11), (5, .12)], [0, .1, .2, 5.4, .4, .7, .2], None, (120, 210), .3),
    'Movie':                  ('Play', [(0, .13), (5, .11)], [.6, .6, .7, .6, 1.7, 1.6, 1.2], (12, .3), None, 0),
    'Dinner with friends':    ('People', [(0, .12), (2.3, .06), (3, .11), (5, .13)], [.3, .5, .7, .9, 2, 2.1, .5], None, None, 0),
    'Called Mom':             ('People', [(0, .14), (5, .15)], [.3, .3, .4, .3, .2, .6, 4.9], None, (15, 60), .3),
    'Coffee with someone':    ('People', [(0, .09), (5, .09)], [.8, .8, .9, .9, 1.1, 1.6, .9], None, None, 0),
    'Concert':                ('Out and about', [(0, .02), (5, .03)], [.3, .3, .5, .9, 2.1, 2.3, .6], (10, .3), None, 0),
    'Farmers market':         ('Out and about', [(0, .05), (5, .09)], [0, 0, 0, 0, 0, 6.6, .4], (8, .95), None, 0),
    'Somewhere new':          ('Out and about', [(0, .05), (2.3, .11), (3, .05), (5, .05)], [.3, .3, .3, .3, .6, 2.6, 2.5], (7, .5), None, 0),
    'Volunteer shift at the harbor radio archive':
                              ('Work', [(0, 0), (2.8, 0), (2.85, .05), (5, .06)], [0, .3, .3, .3, .2, 4.8, 1], None, (120, 240), .9),
}

LINES = {
    'Museum': [
        "Spent most of the day relabeling the {thing} drawers. Oddly satisfying.",
        "A school group asked {friend} whether the {thing} were haunted. {friend} said yes.",
        "Slow day at the museum. Dusted, answered two emails, stared at the {thing}.",
        "We finally found the missing accession card for the {thing}. It was in the box marked MISC.",
        "Someone donated a trunk of {thing}. No note, no name, just the trunk.",
        "Long meeting about the winter program. I drew boats in the margin the whole time.",
        "Gave the afternoon tour. One man corrected me twice and was right once.",
        "Heating is out in the archive again. Worked in a coat.",
        "Quiet morning in the reading room, just me and the radiator.",
        "New intern started. She already reorganized the supply closet and I am a little afraid of her."],
    'Exhibit install': [
        "Installed the {thing} case. It is level now. It was not level at four o'clock.",
        "Lighting test for the new room. The {thing} look twice as old and twice as good.",
        "Hung the last panel at 6:40 and then sat on the floor for a while.",
        "Opening is in days and the wall text still has a typo in it. My typo."],
    'Grant writing': [
        "Cut the budget narrative down to two pages. It was better at four.",
        "Sent the application in with three hours to spare, which is a personal best.",
        "Rewrote the same paragraph about 'community impact' until it meant nothing."],
    'Short stories': [
        "Got the lighthouse story unstuck by deleting the first two pages.",
        "Wrote {n} words before breakfast. Maybe a third of them are any good.",
        "The narrator turned out to be the sister. Everything makes more sense now.",
        "Sat with the draft for an hour and changed one comma. Still counts.",
        "Finished a draft of the ferry story. Putting it in a drawer for a month.",
        "Read the new story out loud to the kitchen. The ending needs to come sooner.",
        "A rejection, but a kind one, with a handwritten line at the bottom.",
        "Figured out the ending in the shower and wrote it down on the back of a receipt."],
    'Sketching': [
        "Drew the {thing} from work from memory. The proportions are a mess but the mood is right.",
        "Filled two pages with hands. Still can't do thumbs.",
        "Sketched people on the bus until one of them noticed."],
    'Pottery': [
        "Threw four bowls and kept one.",
        "First mug with a handle that looks like it belongs to the mug.",
        "Glaze came out completely different from the test tile. Better, honestly.",
        "Trimmed too far and went through the bottom of the big one. Laughed about it eventually.",
        "Kiln opening tonight. The blue pieces survived.",
        "My teacher says to stop fighting the clay. The clay started it."],
    'Reading': [
        "Started {book}. Slow so far but I trust it.",
        "Finished {book} at one in the morning and regret nothing.",
        "Read forty pages of {book} on the couch while it rained.",
        "Gave up on {book}. Life is short.",
        "{friend} lent me {book} and has already asked twice what I think.",
        "Reread the middle of {book} because I missed something important about the uncle."],
    'Cello practice': [
        "Scales, then the slow piece. The shift to fourth position finally feels like a place and not a leap.",
        "Practiced with the mute on so the neighbors would keep liking me.",
        "Played the whole first page without stopping. Not well, but without stopping.",
        "Lesson went fine. Homework is patience, apparently.",
        "Bow hold is falling apart again. Back to long open strings."],
    'Portuguese': [
        "Learned the word for umbrella. Used it on {friend}, who was not impressed.",
        "Twenty minutes of Portuguese. I can now order soup and apologize."],
    'Running': [
        "Ran the river loop, {km} km. Legs heavy for the first half, fine after that.",
        "{km} km in the rain. Passed exactly one other person and we nodded like soldiers.",
        "Easy {km} km. Kept it slow on purpose for once.",
        "Hills. Never again. (Thursday.)",
        "Cold start, good finish. {km} km along the water."],
    'Climbing': [
        "Finally got the yellow route on the back wall. Third week of trying.",
        "Forearms are done. Typed this very slowly.",
        "{friend} belayed and heckled in equal measure."],
    'Swimming': ["Swam at the lake. Water like cold tea.", "Early laps. Had a lane to myself for twenty minutes."],
    'Yoga': ["Yoga on the living room floor. Mostly lay there, to be honest."],
    'Long hike': [
        "Hiked out to the overlook with {friend}. Clouds the whole way, then they opened for about five minutes.",
        "Took the wrong fork and got an extra six kilometers for free.",
        "Lunch on a rock above the treeline. Best sandwich of the year."],
    'Dog walk': [
        "Biscuit found a glove and will not be parted from it.",
        "Biscuit met a much larger dog and pretended not to have seen it.",
        "Long walk with Biscuit along the harbor. Fog so thick the bridge was gone.",
        "Biscuit refused to walk in the rain, so we stood in the doorway together."],
    'Baked bread': ["Bread came out flat but it tastes right.", "Good loaf today. Proper ear on it and everything."],
    'Cooked something new': [
        "Made {dish} from scratch. Used every pan in the house.",
        "Tried {dish}. Too much salt, will do it again.",
        "{dish} for dinner, enough left for two lunches."],
    'Garden': [
        "Put the tomatoes in. It's too early and I know it.",
        "Weeded until my back complained.",
        "First beans. Ate them standing up in the yard.",
        "Something is eating the kale and it isn't us."],
    'Fixed something': [
        "Fixed the dripping tap. It took three trips to the hardware store.",
        "Rehung the back door. It closes now if you believe in it.",
        "Sanded the hallway floor, or some of it. There is dust in my ears."],
    'Crossword': ["Finished the crossword without help. Suspiciously easy."],
    'Video games': ["Stayed up too late trying to beat the flooded level. Didn't.", "Played a few rounds online with {friend}. We are not getting better."],
    'Board game night': ["Board game night at {friend}'s. Lost badly to someone who had never played before.",
                         "Game night ran until midnight because nobody would admit it was over."],
    'Movie': ["Watched an old black-and-white thriller. Everyone in it smokes like it's a job.", "Went to the little cinema. Four people in the whole room."],
    'Dinner with friends': ["Dinner with {friend} and {friend2}. We ordered too much and finished it anyway.",
                            "{friend} cooked. We ended up on the back steps talking until late."],
    'Called Mom': ["Called Mom. The cat has a new enemy.", "Long call with Mom about the old house."],
    'Coffee with someone': ["Coffee with {friend}, who is thinking about quitting. I said what I always say."],
    'Concert': ["Went to hear a string quartet in a church basement. Could see the cellist's left hand the whole time."],
    'Farmers market': ["Market run. Came home with peaches and no money.", "Market was half empty with the weather. Bought too many leeks out of pity."],
    'Somewhere new': ["Took a bus to the end of the line just to see it. There's a very good bakery there.", "Found a used bookshop behind the train station."],
    'Volunteer shift at the harbor radio archive': ["Digitized a tape of a 1962 storm warning. The announcer sounds bored by it.", "Labeled forty reels. Heard a birthday song somebody recorded by accident."],
}
GENERAL = {
    'winter': ["Snow all day.", "Dark by four thirty.", "The windows froze on the inside.", "So cold the snow squeaked."],
    'spring': ["First warm day. Everyone in town looked surprised.", "Rain, then sun, then rain.", "The ice went out overnight.", "Left the window open for the first time this year."],
    'summer': ["Too hot to think.", "Light until almost ten.", "Thunder in the afternoon but nothing came of it.", "Slept with the fan on."],
    'autumn': ["The maples went all at once.", "First frost.", "Wind took down half the leaves.", "Smelled woodsmoke on the way home."],
}
PLAIN = ["Slept badly.", "Slept nine hours.", "Nothing much to report, and that's fine.", "Good day.", "A bit of a write-off, honestly.",
         "Bus was late both ways.", "Leftovers for dinner.", "Felt more like myself today.", "Did the laundry, finally.", "In bed by ten."]
QUIET_NOTES = [None, None, "Stayed in.", "Did nothing on purpose."]

FRIENDS = ['Theo', 'Marguerite', 'Dev', 'Ines', 'Paulo', 'Hattie']
BOOKS = ['The Salt Year', 'A Field Guide to Quiet', 'Nine Winters', 'The Cartographer’s Daughter-in-Law', 'Low Tide Almanac',
         'Everything the Bell Said', 'Small Engines', 'The Ferryman’s Accounts', 'An Orchard in the Dark', 'Letters to a Bridge',
         'The Understudy', 'Weather for Beginners', 'House of Eleven Clocks', 'The Long Portage', 'Minor Saints']
THINGS = ['ship models', 'butterfly', 'button', 'glass negative', 'fishing lure', 'compass', 'bird egg', 'postcard', 'clock parts', 'whale oil lamp']
DISHES = ['Mushroom dumplings', 'Fish stew', 'Handmade noodles', 'Lentil soup', 'Caldo verde', 'Squash curry', 'Rye pancakes', 'Pierogi']


def _curve(points, x):
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / ((x1 - x0) or 1)
    return points[-1][1]


def _season(d):
    return ('winter', 'spring', 'summer', 'autumn')[(d.month % 12) // 3]


class _Deck:
    """Deals from a shuffled list so nothing repeats until everything was used."""
    def __init__(self, rng, items):
        self.rng, self.items, self.hand = rng, list(items), []

    def draw(self):
        if not self.hand:
            self.hand = self.rng.sample(self.items, len(self.items))
        return self.hand.pop()


def generate(end):
    """Return the sample journal as plain data, ending on `end`."""
    rng = random.Random(SEED)
    start = date(end.year - YEARS + 1, 2, 11)
    at = lambda years: start + timedelta(days=round(years * 365.25))
    decks = {k: _Deck(rng, v) for k, v in LINES.items()}
    decks.update({('g', k): _Deck(rng, v) for k, v in GENERAL.items()})
    plain, friends = _Deck(rng, PLAIN), _Deck(rng, FRIENDS)
    books, things, dishes = _Deck(rng, BOOKS), _Deck(rng, THINGS), _Deck(rng, DISHES)

    def line(name):
        text = decks[name].draw()
        a = friends.draw()
        b = next(f for f in FRIENDS if f != a)
        text = (text.replace('{friend2}', b).replace('{friend}', a).replace('{book}', books.draw() if '{book}' in text else '')
                .replace('{thing}', things.draw() if '{thing}' in text else '').replace('{dish}', dishes.draw() if '{dish}' in text else '')
                .replace('{km}', str(rng.choice([4, 5, 5, 6, 6, 7, 8, 9, 10, 12, 14]))).replace('{n}', str(rng.randrange(180, 900, 10))))
        return text[0].upper() + text[1:]

    trips = [  # (start, days, label, lines)
        (at(.46), 6, 'Road trip', ["Drove until the radio stopped working.", "Motel with a neon fish. Perfect."]),
        (at(1.45), 9, 'Olympic Peninsula', ["Moss on everything, including possibly us.", "Walked the beach at low tide and saw nobody.", "Rain on the tent all night."]),
        (at(3.2), 11, 'Lisbon', ["Lisbon. Hills, tiles, and a tram that missed us by an inch.", "Ordered soup and apologized, both in Portuguese.", "Fado in a room the size of a closet.", "Custard tarts for breakfast again. No regrets."]),
        (at(4.42), 5, 'Quebec City', ["Took the train north. Snow the whole way.", "Walked the walls at night."]),
    ]
    away = {}
    for s, n, label, lines in trips:
        for i in range(n):
            away[s + timedelta(days=i)] = (label, lines, i, n)
    gaps = set()
    for years, n in [(.28, 9), (.9, 5), (1.62, 12), (2.28, 6), (2.7, 4), (3.55, 5), (4.15, 7)]:
        gaps.update(at(years) + timedelta(days=i) for i in range(n))
    sick = {at(y) + timedelta(days=i) for y, n in [(.8, 4), (2.05, 3), (3.02, 5), (4.68, 3)] for i in range(n)}

    days, log, energy, d = [], [], 1.0, start
    while d <= end:
        t = (d - start).days / 365.25
        energy = min(1.35, max(.6, energy + rng.uniform(-.13, .13) + (1 - energy) * .12))
        skipped = d in gaps or rng.random() < (.10 if t < 1 else .045)
        if skipped and d < end - timedelta(days=1):          # yesterday and today are always there
            d += timedelta(days=1)
            continue
        if d != end and d not in away and d not in sick and rng.random() < .014:
            days.append({'date': d, 'log': rng.choice(QUIET_NOTES), 'quiet': 1})
            d += timedelta(days=1)
            continue

        todays, text = [], []
        if d in away:
            label, lines, i, n = away[d]
            if i in (0, n - 1):
                todays.append('Travel day')
            todays += [a for a, p in (('Somewhere new', .85), ('Reading', .3), ('Long hike', .3 if label == 'Olympic Peninsula' else 0),
                                      ('Sketching', .25), ('Portuguese', .5 if label == 'Lisbon' else 0)) if rng.random() < p]
            if rng.random() < .8:
                text.append(lines[i % len(lines)] if i < len(lines) * 2 else plain.draw())
        elif d in sick:
            todays += [a for a, p in (('Movie', .4), ('Reading', .4), ('Video games', .3), ('Dog walk', .5 if t > 3.3 else 0)) if rng.random() < p]
            text.append(rng.choice(["Home sick.", "Still sick. Soup.", "Fever broke around noon."]))
        else:
            for name, (_, curve, dow, season, _, _) in ACTIVITIES.items():
                p = _curve(curve, t) * dow[d.weekday()]
                if season:
                    p *= 1 + season[1] * cos((d.month + d.day / 31 - season[0] - .5) * pi / 6)
                if name not in ('Museum', 'Dog walk', 'Called Mom'):
                    p *= energy
                if rng.random() < p:
                    todays.append(name)
            rng.shuffle(todays)
            todays.sort(key=lambda n: n != 'Museum')         # work first, the rest as remembered
            if len(todays) > 8:
                todays = todays[:8]
            if rng.random() < .66:
                # things with only a line or two to say about them come up less often
                told = [n for n in todays if n in LINES and (len(LINES[n]) > 2 or rng.random() < .22)]
                for n in rng.sample(told, min(len(told), rng.choice([1, 1, 2, 2, 3]))):
                    text.append(line(n))
                if rng.random() < .28:
                    text.insert(0, decks[('g', _season(d))].draw())
                if rng.random() < .22 or not text:
                    text.append(plain.draw())
        if d == end:
            todays, text = todays[:2] or ['Reading'], []      # today is still open
        if not todays and not text:
            d += timedelta(days=1)
            continue
        days.append({'date': d, 'log': ' '.join(text) or None, 'quiet': 0,
                     'weight': round(168 - 6 * min(1, max(0, t - 2.9)) + 1.4 * energy + rng.uniform(-1, 1), 1) if t > 2 and d.weekday() == 0 and rng.random() < .8 else None})
        for name in todays:
            spec = ACTIVITIES.get(name)
            minutes = None
            if spec and spec[4] and rng.random() < spec[5]:
                lo, hi = spec[4]
                minutes = max(5, 5 * round((lo + (hi - lo) * rng.betavariate(2, 3)) / 5))
            log.append({'date': d, 'name': name, 'minutes': minutes, 'note': None})
        d += timedelta(days=1)

    notes = {'Reading': [f'“{b}”' for b in BOOKS], 'Running': ['River loop', 'Felt strong', 'Intervals', 'Knee a bit sore'],
             'Cello practice': ['Scales only', 'Second movement', 'Lesson'], 'Short stories': ['Lighthouse draft', 'Ferry story', 'Edits'],
             'Pottery': ['Bowls', 'Glazing', 'Trimming'], 'Cooked something new': DISHES}
    for r in log:
        if r['name'] in notes and rng.random() < .16:
            r['note'] = rng.choice(notes[r['name']])
    marathon = at(3.84)
    marathon += timedelta(days=(6 - marathon.weekday()) % 7)
    if start < marathon <= end:
        log = [r for r in log if not (r['date'] == marathon and r['name'] == 'Running')]
        log.append({'date': marathon, 'name': 'Running', 'minutes': 266, 'note': 'The marathon. 4:26.'})
        text = "Ran the marathon. Four hours and twenty-six minutes. Cried at the bridge, ate an entire pizza, asleep by eight."
        day = next((x for x in days if x['date'] == marathon), None)
        if day:
            day.update(log=text, quiet=0)
        else:
            days.append({'date': marathon, 'log': text, 'quiet': 0, 'weight': None})
    phases = [
        ('Little apartment on 4th Street', start, at(2.3), '#5B7FA6'),
        ('Climbing gym years', at(.55), at(2.1), '#C07840'),
        ('Portland', at(2.3), None, '#6B9E6B'),
        ('Marathon training', at(3.35), marathon, '#A65B5B'),
    ]
    people = [('Me', '#3E7A52', [
                  ('Attic room', 'Duluth, Minnesota', 46.7867, -92.1005, start - timedelta(days=900), None, 'home'),
                  ('4th Street apartment', 'Minneapolis, Minnesota', 44.9778, -93.2650, start - timedelta(days=30), None, 'home'),
                  ('The house on the hill', 'Portland, Maine', 43.6591, -70.2568, at(2.3), None, 'home'),
                  ('Olympic Peninsula', 'Forks, Washington', 47.9504, -124.3855, trips[1][0], trips[1][0] + timedelta(days=9), 'trip'),
                  ('Lisbon', 'Lisbon, Portugal', 38.7223, -9.1393, trips[2][0], trips[2][0] + timedelta(days=11), 'trip'),
                  ('Quebec City', 'Quebec City, Quebec', 46.8139, -71.2080, trips[3][0], trips[3][0] + timedelta(days=5), 'trip')]),
              ('Ines', '#B5573A', [
                  ('Ines, Chicago', 'Chicago, Illinois', 41.8781, -87.6298, start - timedelta(days=400), None, 'home'),
                  ('Ines, Boston', 'Boston, Massachusetts', 42.3601, -71.0589, at(1.7), None, 'home'),
                  ('The house on the hill', 'Portland, Maine', 43.6591, -70.2568, at(2.95), None, 'home')])]
    return {'days': sorted(days, key=lambda x: x['date']), 'log': sorted(log, key=lambda x: x['date']),
            'phases': phases, 'people': people}


def fill(conn, end):
    """Write the sample journal into a new, empty, migrated database."""
    data = generate(end)
    iso = lambda x: x.isoformat() if x else None
    stamp = lambda x: f'{x.isoformat()}T21:00:00'
    conn.executemany('INSERT INTO entries (date, log, weight, quiet, created_at, updated_at) VALUES (?,?,?,?,?,?)',
                     [(iso(x['date']), x['log'], x.get('weight'), x['quiet'], stamp(x['date']), stamp(x['date'])) for x in data['days']])
    cats = {r['name']: r['id'] for r in conn.execute('SELECT id, name FROM categories')}
    first = {}
    for r in data['log']:
        first.setdefault(r['name'], r['date'])
    ids = {}
    for name, d in first.items():
        cat = ACTIVITIES[name][0] if name in ACTIVITIES else 'Out and about'
        ids[name] = conn.execute('INSERT INTO activities (name, category_id, created_at) VALUES (?,?,?)',
                                 (name, cats[cat], stamp(d))).lastrowid
    conn.executemany('INSERT INTO activity_log (date, activity_id, minutes, note, created_at, updated_at) VALUES (?,?,?,?,?,?)',
                     [(iso(r['date']), ids[r['name']], r['minutes'], r['note'], stamp(r['date']), stamp(r['date'])) for r in data['log']])
    conn.executemany('INSERT INTO phases (name, start_date, end_date, color) VALUES (?,?,?,?)',
                     [(n, iso(a), iso(b), c) for n, a, b, c in data['phases']])
    conn.execute('DELETE FROM people')
    for name, color, places in data['people']:
        pid = conn.execute('INSERT INTO people (name, color) VALUES (?,?)', (name, color)).lastrowid
        conn.executemany('INSERT INTO places (person_id, label, address, lat, lng, start_date, end_date, kind) VALUES (?,?,?,?,?,?,?,?)',
                         [(pid, l, a, y, x, iso(s), iso(e), k) for l, a, y, x, s, e, k in places])
