#!/usr/bin/env python3
"""Seed logger.db with one log entry per day from 2012-01-01 to today."""
import sqlite3, os
from datetime import date, timedelta

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'logger.db')

PARAGRAPHS = [
    "Spent the morning reading about the Mars Curiosity rover's latest findings. The images coming back from Gale Crater are genuinely stunning — red dust, layered rock formations, and the sense that something interesting happened there a long time ago. Hard not to feel like a kid again staring at those photos.",
    "Watched a documentary on the history of the internet last night, tracing everything from ARPANET through the dot-com boom. The 90s web aesthetic is getting nostalgic at this point — tiled backgrounds, visitor counters, dancing baby GIFs. A different era of optimism about what interconnection could mean.",
    "Started reading a biography of Nikola Tesla. The guy was genuinely ahead of his time in ways that still feel eerie — wireless energy, alternating current, resonant frequencies. Also clearly had some wild personal quirks, like his obsession with pigeons and his fear of pearls.",
    "Got really deep into a Wikipedia rabbit hole about the Byzantine Empire. It lasted over a thousand years and most people couldn't name three emperors. Justinian's reconquest of Italy feels like it should be in every history class — sweeping, tragic, ultimately futile.",
    "Caught the northern lights forecast and actually stepped outside to look, but too much light pollution here. Still, the idea that charged particles from the sun are colliding with our atmosphere right now and making curtains of green light somewhere is hard to wrap your head around.",
    "Spent some time learning about how coffee is processed — wet method vs. dry method, how elevation affects flavor, why Ethiopian naturals taste like blueberries. It's one of those topics where the more you know, the more interesting a mundane morning ritual becomes.",
    "Read about the James Webb Space Telescope's first deep field image. Thousands of galaxies in a patch of sky the size of a grain of sand held at arm's length. Every dot a galaxy containing hundreds of billions of stars. It's the kind of image that puts a hard reset on whatever was bothering you.",
    "Watched a video essay on brutalist architecture. There's something genuinely compelling about those massive concrete forms — Trellick Tower, the Barbican, the old Boston City Hall. People either love it or hate it, but nobody looks at it and feels nothing.",
    "Listened to a podcast about how chess engines changed the way grandmasters think about the game. Positions that looked objectively lost turn out to have draws hidden 30 moves deep. The machines see things no human can hold in their head, but top players have internalized enough of it to play differently than they did 20 years ago.",
    "Stumbled onto a long read about the golden age of video arcades in the early 80s. Pac-Man, Donkey Kong, Galaga all packed into loud dim rooms. The social experience of watching someone play and waiting your quarter's turn sounds almost quaint now but clearly mattered a lot to the people who were there.",
    "Been thinking about how many programming languages have come and gone. COBOL is still running banking systems, Fortran still does scientific computing, and somehow JavaScript ended up everywhere. The languages that stick are rarely the prettiest — they're the ones that showed up at the right moment.",
    "Listened to a long piece on the history of jazz improvisation — how bebop grew out of musicians wanting to play something nobody else could follow, how Miles Davis kept shedding styles just as he'd mastered them. The willingness to abandon what you're good at is maybe the rarest creative trait.",
    "Read about the Panama Canal expansion project. The new Neopanamax locks took a decade and handled ships 40% longer than the old ones. Container shipping is one of those invisible infrastructure stories that shapes everything about modern life without most people ever thinking about it.",
    "Watched a few clips of old NASA mission control footage from the Apollo era. The technology is laughably primitive by current standards — they had less computing power than a modern thermostat — but the confidence and competence in those rooms is something else. People doing hard things carefully.",
    "Been reading about how typefaces evolved from moveable type through the desktop publishing revolution. Helvetica showing up everywhere in the 70s and 80s, the desktop publishing chaos of the 90s, and then the web forcing legibility issues nobody had thought about at 72dpi on early monitors.",
    "Came across a long article about the history of skyscrapers — the Home Insurance Building in Chicago, the race between the Chrysler and Empire State buildings, and now the Burj Khalifa at 828 meters. The engineering problems that had to be solved just to keep them from swaying themselves to pieces.",
    "Spent an hour reading about the Voyager probes. Both launched in 1977, both still transmitting from interstellar space. The team that receives those signals has to compensate for a 22-hour signal travel time each way. Voyager 1 is over 23 billion kilometers out and we're still in contact.",
    "Read a piece on the economics of streaming and how it changed music discovery. The recommendation engine era replaced the music blog era replaced the MTV era — each one changed what got heard. Algorithms optimizing for engagement seem to flatten things in ways that are hard to articulate but easy to feel.",
    "Watched a documentary about the construction of the Large Hadron Collider. The scale of international cooperation required — 10,000 scientists from over 100 countries — is almost as impressive as the physics. The Higgs boson confirmation in 2012 felt like the whole thing suddenly made sense.",
    "Read about the history of UNIX and how its design philosophy spread through computing. Small tools that do one thing well, composable via pipes. Linus Torvalds writing Linux as a hobby project. A set of decisions made in the early 70s that are still shaping software architecture today.",
    "Listened to a radio play adaptation of an old science fiction short story. The form makes you work harder to build the world — all inference from dialogue and sound design. There's something surprisingly modern about it, like a podcast but from a different time.",
    "Spent some time reading about cryptography history — from Caesar ciphers through the Enigma machine through public-key encryption. The idea that two parties can agree on a shared secret without ever meeting, using only public information, still feels like a magic trick even after you understand the math.",
    "Came across a long piece about the history of photography — daguerreotypes taking 10 minutes of stillness, wet plate collodion, then Kodak making it portable, then digital completely rewriting the economics. Billions of photos taken per day now versus maybe a million total in the 1800s.",
    "Read about the construction of the transcontinental railroad — the Chinese laborers who did most of the dangerous work and rarely got credit, the logistics of moving supplies across the plains, the ceremonial golden spike at Promontory Summit in 1869. Infrastructure as both engineering and politics.",
    "Listened to a podcast on how GPS actually works — the careful synchronization of atomic clocks on satellites, the triangulation from four signals, the deliberate degradation of civilian signals that the military turned off in 2000. Your phone knowing where you are to within a few meters is genuinely astonishing.",
    "Read about the history of the printing press and how quickly it spread after Gutenberg. Within 50 years of moveable type there were printing shops across Europe. The Reformation probably couldn't have happened without cheap pamphlets. A communications technology changing what's thinkable.",
    "Watched a documentary about deep sea exploration — the Mariana Trench, the hydrothermal vents, the bizarre creatures that live in total darkness under crushing pressure. We've explored more of the moon's surface than the ocean floor. The things down there look like something someone made up.",
    "Read an essay about the Fermi paradox and the various proposed solutions. The Great Filter, the Dark Forest hypothesis, the idea that radio-wave civilization might be an evolutionary phase that lasts only a few centuries. The silence is either very reassuring or very alarming depending on which explanation you believe.",
    "Spent time reading about the history of animation — Windsor McCay doing everything by hand, Disney industrializing the process, the near-collapse of hand-drawn animation after the 90s, and now CGI tools that let a small studio do what used to require hundreds of people.",
    "Came across a piece about the economics of open source software. Linux runs most of the internet. PostgreSQL handles enormous amounts of the world's data. Most of it maintained by a handful of volunteers or lightly sponsored developers. The whole thing is held together with goodwill and habit.",
    "Read about how sonar was developed during WWI and then refined for submarine hunting in WWII. The physics of sound underwater, the way temperature gradients create shadow zones where submarines can hide. The whole Cold War cat-and-mouse dynamic with submarines sounds like it would make a great novel.",
    "Listened to a long interview with a documentary filmmaker about the ethics of observational filmmaking — when do you intervene, how do subjects change when they know they're being filmed, whether a scene can be true and staged at the same time. More complicated than it looks.",
    "Read about the history of radio broadcasting — the early chaos before spectrum regulation, the golden age of radio drama, how TV almost killed it and then FM saved it, and now podcasting as basically radio with the gatekeepers removed. Each generation rediscovers the format.",
    "Spent time reading about ancient Roman engineering — aqueducts supplying a city of a million people with clean water, concrete that hardens underwater, roads so well-built that sections survive. And then almost all of it forgotten for a thousand years before being slowly rediscovered.",
    "Came across a fascinating piece on how clocks changed human society — the mechanical clock breaking the day into equal hours instead of variable seasonal ones, factories requiring synchronized labor, railways needing standardized time zones, and eventually atomic clocks accurate to a nanosecond.",
    "Read about the history of the telescope from Galileo's handmade version through Hubble to JWST. Each generation of instrument revealing a universe larger and stranger than the previous generation could imagine. We keep zooming out and finding more.",
    "Watched a video essay on the architecture of Tokyo — the mix of ultra-modern towers and tiny traditional restaurants in alleyways, the density that somehow doesn't feel oppressive, the way transit infrastructure shapes the city rather than roads. A place designed for pedestrians and trains.",
    "Listened to a podcast about how musical notation evolved — neumes scratched in margins of manuscripts, the staff getting added lines, rhythmic notation developing over centuries. The whole system is a remarkable hack that lets information about sound be transmitted across time.",
    "Read about the history of aviation from the Wright Brothers through the jet age through supersonic travel. The pace of change between 1903 and 1969 is almost incomprehensible — from Kitty Hawk to the moon in 66 years, with WWII aircraft in between.",
    "Spent some time reading about early internet culture — BBSes, Usenet, the WELL, the early web. The sense of a small community of weirdos who thought this thing could change everything, before it actually changed everything in ways they didn't quite predict.",
    "Read a long piece on the psychology of color — how cultures assign wildly different meanings to the same colors, how language shapes color perception, why sports teams in red seem to win more in close competitions. The line between perception and interpretation gets very blurry.",
    "Came across an article about the history of libraries — from the Library of Alexandria to the Carnegie library network to the digital archive question. What it means to try to preserve knowledge and who gets to decide what's worth keeping.",
    "Listened to a podcast about how satellites changed weather forecasting. Before geostationary weather satellites in the 1960s, a hurricane approaching land might give only hours of warning. The invisible infrastructure of orbital observation we completely take for granted.",
    "Read about how the development of the steam engine compounded on itself — Newcomen's atmospheric engine, Watt's separate condenser, and then the railroad network that industrialization built and was built by. The feedback loop between energy technology and economic organization.",
    "Watched a documentary about the Apollo 13 mission. The improvised CO2 scrubber, the slingshot around the moon, the reentry calculation done by hand with a slide rule as a backup. What impresses me most isn't the heroics but the meticulous work that made recovery possible at all.",
    "Read about how nuclear power works and why the designs that actually got built aren't necessarily the designs that should have been built. Molten salt reactors, thorium fuel cycles, the politics of weapons programs shaping civilian reactor choices. Technological lock-in is strange.",
    "Spent time reading about the history of video games from Pong through the console wars through the indie game explosion. The way constraints — limited RAM, tiny cartridges, two-button controllers — forced creative solutions that became beloved aesthetics.",
    "Read an essay about the concept of emergence — how complex behavior arises from simple rules. Ant colonies, traffic patterns, the stock market, consciousness maybe. The hard part is that you can't predict the emergent behavior from the rules; you have to watch it happen.",
    "Came across a piece on the history of newspapers — penny press democratizing news, yellow journalism, the mid-20th century as peak newspaper, and then the internet gutting classified ads which were the economic engine. The story of an information ecosystem disrupting itself.",
]

def seed():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    start = date(2012, 1, 1)
    end = date.today()
    delta = (end - start).days + 1

    count = 0
    skipped = 0
    d = start
    for i in range(delta):
        ds = d.isoformat()
        cur.execute("SELECT 1 FROM entries WHERE date = ?", (ds,))
        row = cur.fetchone()
        para = PARAGRAPHS[i % len(PARAGRAPHS)]
        now = ds + "T12:00:00"
        if row:
            cur.execute(
                "UPDATE entries SET log = ?, updated_at = ? WHERE date = ? AND (log IS NULL OR log = '')",
                (para, now, ds)
            )
            if cur.rowcount:
                count += 1
            else:
                skipped += 1
        else:
            cur.execute(
                "INSERT INTO entries (date, log, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (ds, para, now, now)
            )
            count += 1
        d += timedelta(days=1)

    conn.commit()
    conn.close()
    print(f"Inserted {count} entries, skipped {skipped} existing.")

if __name__ == "__main__":
    seed()
