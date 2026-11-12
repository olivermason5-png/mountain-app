"""Builds frontend/data/food-picks.json from researched places. Coordinates are used here only to
estimate drive times from each area's main trailhead; they are not saved."""
import json
import math
from pathlib import Path

from beer_trail import BEER_TRAIL, MEMBERS

TRAIL_MAX_MIN = 45  # breweries offered for an area: up to this rough drive time
# Towns on the usual drives home toward southern New England from each area, by road (I-93, NH-16,
# US-302, NH-112, NH-118, NH-101, NH-104 and US-4/I-89), so breweries there are on the way.
ON_THE_WAY = {
  "crawford-notch": {"Intervale", "North Conway", "Conway", "Franconia", "Lincoln", "North Woodstock"},
  "pinkham-notch": {"Intervale", "North Conway", "Conway", "West Ossipee", "Ossipee"},
  "franconia-notch": {"Lincoln", "North Woodstock", "Campton", "Plymouth", "Ashland"},
  "kancamagus-west": {"Lincoln", "North Woodstock", "Campton", "Plymouth", "Ashland"},
  "waterville-campton": {"Campton", "Plymouth", "Ashland"},
  "conway": {"Conway", "West Ossipee", "Ossipee"},
  "moosilauke": {"North Woodstock", "Lincoln", "Campton", "Plymouth", "Ashland"},
  "monadnock": {"Peterborough", "Milford"},
  "cardigan": {"Bristol", "Franklin", "Enfield", "New London"},
  "mount-major": {"Epsom"},
  "kearsarge": {"Concord"},
  "ossipee": set(),
  "squam": {"Ashland", "Concord"},
  "pack-monadnock": {"Milford"},
  "north-conway": {"North Conway", "Conway", "West Ossipee", "Ossipee"},
  "randolph": {"Intervale", "North Conway", "Conway"},
  "pawtuckaway": set(),
  "sandwich-range": {"West Ossipee", "Ossipee"},
  "jefferson": set(),
  "upper-valley": set(),
  "north-country": set(),
  "twin-mountain": {"Franconia", "Lincoln", "North Woodstock"},
  "gorham": {"Intervale", "North Conway", "Conway"},
}

def miles(a, b):  # straight-line distance
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 3958.8 * math.asin(math.sqrt(h))

def drive_min(a, b):  # straight line x 1.3 for winding roads, at 35 mph, rounded to 5 minutes
    return max(5, 5 * round(miles(a, b) * 1.3 / 35 * 60 / 5))

# Littleton and Bethlehem, a short drive north of Franconia Notch and west of Twin Mountain.
LITTLETON_BETHLEHEM = [
    ("Littleton Freehouse Taproom & Eatery", "Taproom", "beer", "american;burger", "29 Cottage St, Littleton, NH", (44.3070, -71.7725),
     "Father-and-daughter taproom in Littleton's River District: 16 taps of New England craft beer and a big pub menu. Closed Mondays."),
    ("Rooted On Main", "Restaurant", "meal", "american;burger", "30 Main St, Littleton, NH", (44.3060, -71.7712),
     "New on Main Street in 2026: comfort food with a twist, like a Vermont cheddar burger and braised short rib, plus mocktails."),
    ("Surf Noodle Bar", "Restaurant", "meal", "noodle;ramen", "339 Meadow St, Littleton, NH", (44.3020, -71.7830),
     "Ramen and noodle bowls, with bubble tea. Closed Sundays."),
    ("Baltic Kitchen", "Restaurant", "meal", "polish", "183 Cottage St, Littleton, NH", (44.3085, -71.7780),
     "Small Polish kitchen: handmade pierogi, kielbasa and stuffed cabbage. Open weekends only."),
    ("Jack & Fin's", "Bakery", "sweet", "breakfast;sandwich", "42 Main St, Littleton, NH", (44.3061, -71.7708),
     "Cupcakes, some of them vegan, and breakfast sandwiches. Closed Sundays."),
    ("The Place Above the Notch", "Café", "quick", "coffee", "2061 Main St, Bethlehem, NH", (44.2803, -71.6890),
     "Small coffee roaster in Bethlehem: lattes, tea and kombucha for the drive."),
    ("Super Secret Ice Cream", "Ice cream", "sweet", "ice_cream", "2213 Main St, Bethlehem, NH", (44.2808, -71.6820),
     "Small-batch ice cream from scratch with local dairy; a James Beard Award semifinalist."),
    ("Northern Frosty Bar", "Ice cream", "sweet", "ice_cream;seafood", "356 Union St, Littleton, NH", (44.3110, -71.7600),
     "Classic ice cream stand with soft serve, shakes and sundaes, plus fried food and lobster rolls. Closed Tuesdays and Wednesdays."),
]

AREAS = {
  "crawford-notch": ("Crawford Notch", (44.2183, -71.4113), ["pierce", "eisenhower", "jackson", "willard", "arethusa-falls", "zealand-falls", "willey-range", "jefferson", "monroe", "hale", "zealand-mountain", "avalon", "webster", "crawford"], [
    ("AMC Highland Center", "Lodge café", "meal", None, "US-302, Bretton Woods, NH", (44.2201, -71.4121),
     "Right at the trailheads: a café for lunch and a hearty dinner open to the public."),
    ("Fabyan's Station", "Pub", "beer", "burger;pizza", "US-302, Bretton Woods, NH", (44.2638, -71.4578),
     "Casual pub in a restored 1800s train station across from Bretton Woods: burgers and local beer."),
    ("Munroe's Family Restaurant", "Restaurant", "meal", "breakfast;sandwich", "633 US-3, Twin Mountain, NH", (44.2785, -71.5428),
     "Small family restaurant for breakfast and lunch, with a pet-friendly patio. Open daily 8 AM to 2 PM."),
    ("YaYa's Market and Deli", "Deli", "quick", "sandwich;pizza", "130 Route 3 North, Twin Mountain, NH", (44.2745, -71.5402),
     "Huge subs, pizza and homemade treats; a long-time favorite of hikers and skiers."),
    ("Rek-Lis Brewing Company", "Brewery", "beer", "pizza", "2085 Main St, Bethlehem, NH", (44.2805, -71.6879),
     "Brewery with a big menu, outdoor seating and live music most nights."),
  ]),
  "pinkham-notch": ("Pinkham Notch", (44.2572, -71.2533), ["washington", "tuckerman-ravine", "carters", "wildcats", "isolation"], [
    ("Eastern Depot Restaurant", "Restaurant", "meal", "breakfast;american", "443 Main St, Gorham, NH", (44.3870, -71.1810),
     "Family-owned for nearly 30 years, everything homemade: big breakfasts, burgers, fish and chips and meatloaf."),
    ("Nonna's Kitchen", "Restaurant", "meal", "italian", "19 Exchange St, Gorham, NH", (44.3880, -71.1755),
     "Family Italian named for the chef's grandmother: fresh pasta made to order. Dinner from 4 PM, Wednesday to Sunday (to Saturday in winter)."),
    ("Big Day Brewing", "Brewery", "beer", None, "20 Glen Rd, Gorham, NH", (44.3890, -71.1750),
     "Small nano brewery in Gorham, about 20 minutes north of the trailhead on Route 16."),
    ("Wildcat Inn & Tavern", "Tavern", "beer", "american", "94 Main St, Jackson, NH", (44.1449, -71.1805),
     "Cozy ski-lodge tavern in Jackson village, often with live music."),
    ("Shovel Handle Pub", "Pub", "beer", "burger", "357 Black Mountain Rd, Jackson, NH", (44.1656, -71.1656),
     "Relaxed pub at Whitney's Inn: big burgers, ribs and fire pits."),
    ("J-Town Deli & Country Store", "Deli", "quick", "sandwich", "174 Main St, Jackson, NH", (44.1473, -71.1864),
     "Homemade sandwiches, whoopie pies and ice cream to go."),
    ("Moat Mountain Smokehouse & Brewing Co.", "Brewery", "beer", "barbecue;pizza", "3378 White Mountain Hwy, North Conway, NH", (44.0685, -71.1436),
     "The valley's classic brewpub: house beer and smokehouse food."),
  ]),
  "franconia-notch": ("Franconia Notch", (44.1422, -71.6812), ["franconia-ridge", "cannon", "lonesome-lake", "pemigewasset", "artists-bluff", "liberty-flume", "kinsmans", "garfield", "hi-cannon-loop", "lafayette-greenleaf", "bald-peak"], [
    ("Polly's Pancake Parlor", "Breakfast", "meal", "pancake;breakfast", "672 Sugar Hill Rd, Sugar Hill, NH", (44.2213, -71.7749),
     "Pancakes made to order since 1938. Breakfast and lunch only, so it suits an early finish."),
    ("Iron Furnace Brewing", "Brewery", "beer", "pizza;sandwich", "115 Main St, Franconia, NH", (44.2315, -71.7550),
     "Family-run brewery with pizza and paninis."),
    ("Woodstock Inn Brewery", "Brewpub", "beer", "burger", "135 Main St, North Woodstock, NH", (44.0324, -71.6869),
     "Big, busy brewpub in North Woodstock; a post-hike classic."),
    ("Black Mtn. Burger Co.", "Restaurant", "meal", "burger", "264 Main St, Lincoln, NH", (44.0495, -71.6594),
     "Creative burgers and local beer; expect a wait on weekends."),
    *LITTLETON_BETHLEHEM,
  ]),
  "kancamagus-west": ("the Kancamagus, Lincoln side", (44.0410, -71.5050), ["hancock", "greeley-ponds", "bonds", "owls-head"], [
    ("Gordi's Fish & Steak House", "Restaurant", "meal", "seafood;steak", "260 Main St, Lincoln, NH", (44.0457, -71.6740),
     "Family-owned seafood and steak house; half its owners are former Olympic skiers, and the walls are full of ski history."),
    ("Basecamp Brewing Co.", "Brewpub", "beer", "burger", "25 S Mountain Dr, Lincoln, NH", (44.0430, -71.6689),
     "Roomy brewpub at the Lincoln end of the Kancamagus with comfort food."),
    ("El Charro", "Restaurant", "meal", "mexican", "Paper Mill Dr, Lincoln, NH", (44.0412, -71.6705),
     "Mexican food and big margaritas in Lincoln."),
    ("Black Mtn. Burger Co.", "Restaurant", "meal", "burger", "264 Main St, Lincoln, NH", (44.0495, -71.6594),
     "Creative burgers and local beer; expect a wait on weekends."),
    ("Fired On The Mtn. Cafe", "Bakery", "sweet", "vegetarian;coffee", "437 US-3 North, Lincoln, NH", (44.0694, -71.6864),
     "Vegetarian café and bakery: coffee, breakfast sandwiches and baked goods. Closes early afternoon."),
  ]),
  "waterville-campton": ("Waterville Valley and Campton", (43.9654, -71.5271), ["tecumseh", "osceola", "welch-dickey", "tripyramid", "stinson", "sandwich-dome"], [
    ("Benton's Sugar Shack", "Breakfast", "meal", "breakfast;pancake", "2010 Route 175, Thornton, NH", (43.8850, -71.6730),
     "Six generations of the Benton family making maple syrup, poured over pancakes and fresh bread. Breakfast Thursday to Sunday, until noon or 2 PM."),
    ("Dam Brewhouse", "Brewery", "beer", None, "1323 NH Route 175, Campton, NH", (43.8640, -71.6356),
     "Small local brewery with outdoor seating and a food truck."),
    ("Mad River Coffee House", "Café", "quick", "coffee;sandwich", "18 Six Flags Rd, Campton, NH", (43.8503, -71.6406),
     "Fresh-roasted coffee, sandwiches and cookies by the I-93 exit."),
    ("Kalki Indian Cuisine", "Restaurant", "meal", "indian", "41 Village Rd, Waterville Valley, NH", (43.9501, -71.5064),
     "Indian food with a full bar in Waterville Valley."),
    ("Six Burner Bistro", "Restaurant", "meal", "american", "13 Main St, Plymouth, NH", (43.7535, -71.6875),
     "Cozy bistro in Plymouth for a sit-down dinner on the way home."),
  ]),
  "conway": ("Conway and the Kancamagus east", (44.0300, -71.3400), ["chocorua", "carrigain", "dianas-baths", "table", "sabbaday-falls", "hedgehog", "potash"], [
    ("Peach's Restaurant", "Breakfast", "meal", "breakfast;coffee", "2506 White Mountain Hwy, North Conway, NH", (44.0420, -71.1290),
     "Family-owned breakfast and lunch spot in a homey house; breakfast all day. 8 AM to 2 PM, closed Tuesdays and Wednesdays."),
    ("Almost There", "Restaurant", "meal", "burger;american", "1287 Route 16, Albany, NH", (43.9543, -71.1925),
     "Second-generation family restaurant on Route 16 near Chocorua: burgers, steaks, fish and chips. Closed Wednesdays."),
    ("Tuckerman Brewing", "Brewery", "beer", "pizza", "66 Hobbs St, Conway, NH", (43.9739, -71.1305),
     "Long-running Conway brewery with a big patio and pizza."),
    ("Delaney's Hole in the Wall", "Pub", "meal", "sushi;american", "2966 White Mountain Hwy, North Conway, NH", (44.0585, -71.1358),
     "Log-cabin pub known for sushi, lobster rolls and ribs."),
    ("El Reparo", "Restaurant", "meal", "mexican", "12 US-302, Glen, NH", (44.1111, -71.1803),
     "Mexican food and margaritas in Glen."),
    ("Moat Mountain Smokehouse & Brewing Co.", "Brewery", "beer", "barbecue;pizza", "3378 White Mountain Hwy, North Conway, NH", (44.0685, -71.1436),
     "The valley's classic brewpub: house beer and smokehouse food."),
  ]),
  "moosilauke": ("Mount Moosilauke", (43.9938, -71.8145), ["moosilauke", "black-benton"], [
    ("Calamity Jane's Restaurant", "Diner", "meal", "breakfast;american", "21 Water St, Warren, NH", (43.9243, -71.8918),
     "Old-fashioned diner in Warren with huge breakfasts. Closes mid-afternoon most days."),
    ("Ore Mill Bar & Grille", "Bar & grill", "beer", "burger", "17 Lake Tarleton Rd, Warren, NH", (43.9226, -71.8910),
     "Small bar and grill in Warren; open late in the week."),
    ("Woodstock Inn Brewery", "Brewpub", "beer", "burger", "135 Main St, North Woodstock, NH", (44.0324, -71.6869),
     "Big, busy brewpub in North Woodstock; a post-hike classic."),
    ("Black Mtn. Burger Co.", "Restaurant", "meal", "burger", "264 Main St, Lincoln, NH", (44.0495, -71.6594),
     "Creative burgers and local beer; expect a wait on weekends."),
  ]),
  "monadnock": ("Mount Monadnock", (42.8452, -72.0870), ["monadnock"], [
    ("Dublin Road Taproom and Eatery", "Taproom", "beer", "burger", "53 Dublin Rd, Jaffrey, NH", (42.8325, -72.0631),
     "Taproom with burgers and mountain views, minutes from the park."),
    ("Kimball Farm Jaffrey", "Ice cream", "sweet", "ice_cream;seafood", "158 Turnpike Rd, Jaffrey, NH", (42.8096, -72.0077),
     "Huge ice cream cones, plus fried seafood and lobster rolls."),
    ("La Piñata Mexican Grill", "Restaurant", "meal", "mexican", "79 Hadley Rd, Jaffrey, NH", (42.8233, -71.9966),
     "Fresh Mexican food and margaritas in Jaffrey."),
    ("Harlow's Pub", "Pub", "beer", "american", "3 School St, Peterborough, NH", (42.8766, -71.9504),
     "Friendly pub in downtown Peterborough with live music on weekends."),
  ]),
  "cardigan": ("Mount Cardigan", (43.6448, -71.9390), ["cardigan"], [
    ("Poor House Bar-B-Q", "Restaurant", "meal", "barbecue", "971 US-4, Canaan, NH", (43.6466, -72.0116),
     "Smoked meats and cornbread in Canaan."),
    ("Chappy's", "Diner", "meal", "breakfast;burger", "1182 US-4, Canaan, NH", (43.6463, -72.0111),
     "Breakfast and lunch diner in Canaan; closes early afternoon."),
    ("Cardigan Country Store", "Country store", "sweet", "barbecue;donut", "231 Lake St, Bristol, NH", (43.5954, -71.7451),
     "Apple cider donuts, pies and a small barbecue spot out back."),
  ]),
  "mount-major": ("Mount Major and Alton Bay", (43.5193, -71.2727), ["mount-major"], [
    ("Karen's Bun 'N Bowl", "Restaurant", "meal", "breakfast;burger", "11A Village Circle, Alton, NH", (43.4528, -71.2187),
     "Family-owned spot in Alton village for breakfast, burgers and sandwiches. Closes at 3 PM (11:30 AM Sundays), closed Mondays."),
    ("Pop's Clam Shell", "Seafood shack", "meal", "seafood", "55 Mt Major Hwy, Alton Bay, NH", (43.4785, -71.2370),
     "Fried clams and onion rings, run by three generations of the Benton family since 1945. Summer only: May to August."),
    ("Shibley's at the Pier", "Restaurant", "meal", "american", "42 Mt Major Hwy, Alton Bay, NH", (43.4766, -71.2376),
     "Lakeside lunch and dinner on the Alton Bay pier. Seasonal: closed from late October until spring."),
    ("Burnt Timber Brewing & Tavern", "Brewpub", "beer", None, "96 Lehner St, Wolfeboro, NH", (43.5862, -71.2080),
     "Brewery and tavern in Wolfeboro, a short drive around the lake."),
  ]),
  "kearsarge": ("Mount Kearsarge", (43.3901, -71.8679), ["kearsarge"], [
    ("The Local", "Restaurant", "meal", "burger;american", "15 E Main St, Warner, NH", (43.2805, -71.8148),
     "Recommended by the Mt. Kearsarge Indian Museum: burgers, meatloaf and pub food in Warner village. 11 AM to 8 PM, closed Sundays."),
    ("Reed's North", "Tavern", "meal", "american", "2 E Main St, Warner, NH", (43.2806, -71.8158),
     "Recommended by the Mt. Kearsarge Indian Museum: New England comfort food and cocktails in Warner, on the way home."),
    ("Blue Loon Bakery", "Bakery", "quick", "coffee;sandwich", "12 Lovering Ln, New London, NH", (43.4148, -71.9855),
     "Independent bakery making its bread and pastries from scratch, plus breakfast and lunch. 7 AM to 2 PM, closed Mondays and Tuesdays."),
    ("Cafe One East", "Café", "quick", "coffee;sandwich", "1 E Main St, Warner, NH", (43.2812, -71.8150),
     "Locally owned café in Warner village, on the way home: coffee, smoothies and breakfast and lunch sandwiches."),
    ("Peter Christian's Tavern", "Tavern", "meal", "burger;american", "195 Main St, New London, NH", (43.4139, -71.9856),
     "Cozy tavern on Main Street in New London: burgers, sandwiches and pub food."),
    ("Flying Goose Brew Pub", "Brewpub", "beer", "american", "40 Andover Rd, New London, NH", (43.3995, -71.9603),
     "Brewpub with its own beer, now also called Four Corners Grille; about 10 minutes from the park."),
  ]),
  "ossipee": ("the Ossipee Mountains", (43.7108, -71.2920), ["shaw", "roberts"], [
    ("Lydia's Cafe", "Café", "meal", "american;breakfast", "17 S Main St, Wolfeboro, NH", (43.5843, -71.2075),
     "Family café named for its matriarch: homemade soups, quiche, pot roast and pies from family recipes."),
    ("Yum Yum Shop", "Bakery", "sweet", "donut;ice_cream", "16 N Main St, Wolfeboro, NH", (43.5866, -71.2101),
     "Family-owned bake shop and ice cream parlor since 1948, known for its frosted gingerbread men."),
    ("Burnt Timber Brewing & Tavern", "Brewpub", "beer", None, "96 Lehner St, Wolfeboro, NH", (43.5862, -71.2080),
     "Brewery and tavern in Wolfeboro, on the drive down the lake."),
  ]),
  "squam": ("Squam Lake", (43.7897, -71.5646), ["west-rattlesnake", "morgan-percival", "israel"], [
    ("Walter's Basin", "Restaurant", "meal", "seafood;american", "859 US-3, Holderness, NH", (43.7310, -71.5920),
     "Lakefront restaurant on Little Squam: seafood, fish fry and steaks, with tables by the water."),
    ("Squam Lake Marketplace", "Market", "quick", "sandwich;coffee", "863 US-3, Holderness, NH", (43.7321, -71.5885),
     "Modern general store in Holderness: made-to-order sandwiches, coffee and baked goods."),
    ("Cafe Monte Alto", "Café", "quick", "coffee;sandwich", "83 Main St, Plymouth, NH", (43.7577, -71.6878),
     "Family-run coffee shop that grows and roasts its own coffee: breakfast sandwiches, deli lunches and baked goods."),
  ]),
  "pack-monadnock": ("Pack Monadnock", (42.8501, -71.8873), ["pack-monadnock"], [
    ("Nonie's Restaurant & Bakery", "Restaurant", "meal", "breakfast;sandwich", "28 Grove St, Peterborough, NH", (42.8796, -71.9509),
     "Family-run breakfast and lunch spot with a bakery: breakfast all day, homemade soups and pies."),
    ("Peterborough Diner", "Diner", "meal", "breakfast;burger", "10 Depot St, Peterborough, NH", (42.8787, -71.9515),
     "Classic dining-car diner in downtown Peterborough, a stop for presidential candidates for decades."),
    ("Ava Marie Chocolates", "Chocolate shop", "sweet", "ice_cream", "43 Grove St, Peterborough, NH", (42.8791, -71.9505),
     "Handmade chocolates and premium ice cream, with seats inside and out."),
    ("Harlow's Pub", "Pub", "beer", "american", "3 School St, Peterborough, NH", (42.8766, -71.9504),
     "Friendly pub in downtown Peterborough with live music on weekends."),
  ]),
  "north-conway": ("North Conway", (44.0905, -71.1290), ["kearsarge-north", "north-moat", "iron", "south-moat", "north-doublehead", "tremont"], [
    ("Peach's Restaurant", "Breakfast", "meal", "breakfast;coffee", "2506 White Mountain Hwy, North Conway, NH", (44.0420, -71.1290),
     "Family-owned breakfast and lunch spot in a homey house; breakfast all day. 8 AM to 2 PM, closed Tuesdays and Wednesdays."),
    ("Delaney's Hole in the Wall", "Pub", "meal", "sushi;american", "2966 White Mountain Hwy, North Conway, NH", (44.0585, -71.1358),
     "Log-cabin pub known for sushi, lobster rolls and ribs."),
    ("Moat Mountain Smokehouse & Brewing Co.", "Brewery", "beer", "barbecue;pizza", "3378 White Mountain Hwy, North Conway, NH", (44.0685, -71.1436),
     "The valley's classic brewpub: house beer and smokehouse food."),
  ]),
  "randolph": ("the Northern Presidentials", (44.3716, -71.2888), ["adams", "madison"], [
    ("Eastern Depot Restaurant", "Restaurant", "meal", "breakfast;american", "443 Main St, Gorham, NH", (44.3870, -71.1810),
     "Family-owned for nearly 30 years, everything homemade: big breakfasts, burgers, fish and chips and meatloaf."),
    ("Nonna's Kitchen", "Restaurant", "meal", "italian", "19 Exchange St, Gorham, NH", (44.3880, -71.1755),
     "Family Italian named for the chef's grandmother: fresh pasta made to order. Dinner from 4 PM, Wednesday to Sunday (to Saturday in winter)."),
    ("Big Day Brewing", "Brewery", "beer", None, "20 Glen Rd, Gorham, NH", (44.3890, -71.1750),
     "Small nano brewery in Gorham, about 15 minutes east of the trailhead."),
  ]),
  "pawtuckaway": ("Pawtuckaway", (43.1019, -71.1880), ["pawtuckaway"], []),
  "sandwich-range": ("the Sandwich Range", (43.9150, -71.3570), ["passaconaway-whiteface"], [
    ("Rosie's Restaurant", "Restaurant", "meal", "breakfast;american", "Tamworth, NH", (43.8590, -71.2630),
     "Family-owned home cooking in Tamworth for over 30 years: big breakfasts, famous French toast, and lunch."),
    ("Almost There", "Restaurant", "meal", "burger;american", "1287 Route 16, Albany, NH", (43.9543, -71.1925),
     "Second-generation family restaurant on Route 16 near Chocorua: burgers, steaks, fish and chips. Closed Wednesdays."),
  ]),
  "upper-valley": ("Lyme and Hanover", (43.8098, -72.0700), ["smarts"], [
    ("Stella's Italian Kitchen & Market", "Italian deli", "meal", "italian;sandwich;pizza", "Main St, Lyme, NH", (43.8090, -72.1560),
     "Lyme's café and Italian kitchen: subs, lasagna, pizza and pastries, all to go, a few minutes from the trailhead."),
    ("Lou's Restaurant & Bakery", "Breakfast", "meal", "breakfast;bakery", "30 S Main St, Hanover, NH", (43.7010, -72.2895),
     "Hanover institution since 1947: breakfast and lunch, with everything baked in the back. Busy on weekends."),
    ("Jan's Fairlee Diner", "Diner", "meal", "breakfast;american", "Route 5, Fairlee, VT", (43.9079, -72.1440),
     "Classic diner across the river in Fairlee, reopened in 2022."),
  ]),
  "north-country": ("Nash Stream and Lancaster", (44.6570, -71.4610), ["north-percy"], [
    ("Polish Princess Bakery", "Bakery", "sweet", "bakery;coffee", "73 Main St, Lancaster, NH", (44.4889, -71.5698),
     "One of the last old-time Polish bakeries in New Hampshire: breads and pastries to share. Wednesday to Sunday, until 2 PM."),
    ("Grandma's Kitchen", "Restaurant", "meal", "breakfast;american", "Route 3, Whitefield, NH", (44.3880, -71.6110),
     "Family-owned since 1994, with big, affordable plates; known for its Thursday all-you-can-eat fish fry."),
  ]),
  "jefferson": ("Jefferson", (44.4186, -71.4668), ["waumbek"], [
    ("Eastern Depot Restaurant", "Restaurant", "meal", "breakfast;american", "443 Main St, Gorham, NH", (44.3870, -71.1810),
     "Family-owned for nearly 30 years, everything homemade: big breakfasts, burgers, fish and chips and meatloaf."),
    ("Nonna's Kitchen", "Restaurant", "meal", "italian", "19 Exchange St, Gorham, NH", (44.3880, -71.1755),
     "Family Italian named for the chef's grandmother: fresh pasta made to order. Dinner from 4 PM, Wednesday to Sunday (to Saturday in winter)."),
    ("Big Day Brewing", "Brewery", "beer", None, "20 Glen Rd, Gorham, NH", (44.3890, -71.1750),
     "Small nano brewery in Gorham, east of the trailhead on Route 2."),
  ]),
  "twin-mountain": ("Twin Mountain", (44.2378, -71.5477), ["twins", "galehead", "middle-sugarloaf"], [
    ("Munroe's Family Restaurant", "Restaurant", "meal", "breakfast;sandwich", "633 US-3, Twin Mountain, NH", (44.2785, -71.5428),
     "Small family restaurant for breakfast and lunch, with a pet-friendly patio. Open daily 8 AM to 2 PM."),
    ("YaYa's Market and Deli", "Deli", "quick", "sandwich;pizza", "130 Route 3 North, Twin Mountain, NH", (44.2745, -71.5402),
     "Huge subs, pizza and homemade treats; a long-time favorite of hikers and skiers."),
    ("Fabyan's Station", "Pub", "beer", "burger;pizza", "US-302, Bretton Woods, NH", (44.2638, -71.4578),
     "Casual pub in a restored 1800s train station across from Bretton Woods: burgers and local beer."),
    ("Rek-Lis Brewing Company", "Brewery", "beer", "pizza", "2085 Main St, Bethlehem, NH", (44.2805, -71.6879),
     "Brewery with a big menu, outdoor seating and live music most nights."),
    *LITTLETON_BETHLEHEM,
  ]),
  "gorham": ("Gorham", (44.388, -71.165), ["moriah", "cabot", "hayes", "pine-gorham"], [
    ("Eastern Depot Restaurant", "Restaurant", "meal", "breakfast;american", "443 Main St, Gorham, NH", (44.3870, -71.1810),
     "Family-owned for nearly 30 years, everything homemade: big breakfasts, burgers, fish and chips and meatloaf."),
    ("Nonna's Kitchen", "Restaurant", "meal", "italian", "19 Exchange St, Gorham, NH", (44.3880, -71.1755),
     "Family Italian named for the chef's grandmother: fresh pasta made to order. Dinner from 4 PM, Wednesday to Sunday (to Saturday in winter)."),
    ("Big Day Brewing", "Brewery", "beer", None, "20 Glen Rd, Gorham, NH", (44.3890, -71.1750),
     "Small nano brewery in Gorham, on Glen Road just off Main Street."),
  ]),
}

TRAIL_NAMES = {name for name, _, _ in BEER_TRAIL}
# Picks confirmed as family-owned (from each place's own site or its town's visitor guide), which
# the page says so and puts first.
FAMILY_OWNED = {"Polly's Pancake Parlor", "Iron Furnace Brewing", "Karen's Bun 'N Bowl", "Pop's Clam Shell",
                "Lydia's Cafe", "Yum Yum Shop", "Almost There", "Munroe's Family Restaurant", "Eastern Depot Restaurant",
                "Nonna's Kitchen", "Gordi's Fish & Steak House", "Benton's Sugar Shack", "Peach's Restaurant",
                "Cafe Monte Alto", "Nonie's Restaurant & Bakery", "Rosie's Restaurant",
                "Littleton Freehouse Taproom & Eatery", "Super Secret Ice Cream", "Grandma's Kitchen"}
# Picks open only part of the year: first and last month open. The page leaves them out otherwise.
SEASONS = {"Pop's Clam Shell": [5, 8], "Shibley's at the Pier": [5, 10]}
# Picks open only part of the day, from each place's own posted hours: the latest they close, and
# for dinner-only places the time they open. The page leaves them out when you'd get there outside it.
CLOSES = {"The Local": "20:00", "Karen's Bun 'N Bowl": "15:00", "Benton's Sugar Shack": "14:00", "Peach's Restaurant": "14:00",
          "Munroe's Family Restaurant": "14:00", "Blue Loon Bakery": "14:00",
          "Cafe Monte Alto": "17:00", "Littleton Freehouse Taproom & Eatery": "21:00", "Surf Noodle Bar": "21:00",
          "Baltic Kitchen": "17:00", "Jack & Fin's": "16:00", "The Place Above the Notch": "14:00",
          "Northern Frosty Bar": "20:00", "Polish Princess Bakery": "14:00"}
OPENS = {"Nonna's Kitchen": "16:00"}
areas, hikes = {}, {}
for key, (name, trailhead, hike_ids, places) in AREAS.items():
    # Nearest first by exact distance, so breweries that round to the same drive time keep their true order.
    # Beer Trail stops and other association members together, so a member can be the closest.
    breweries = [{"name": n, "address": a, "drive_min": drive_min(trailhead, at), "beer_trail": n in TRAIL_NAMES,
                  "on_the_way": a.split(", ")[-2] in ON_THE_WAY[key]}
                 for n, a, at in sorted(BEER_TRAIL + MEMBERS, key=lambda b: miles(trailhead, b[2]))]
    areas[key] = {"name": name, "picks": [
        {"name": n, "kind": k, "choice": c, "cuisine": cu, "address": a, "drive_min": drive_min(trailhead, at), "why": w,
         "beer_trail": n in TRAIL_NAMES, "family_owned": n in FAMILY_OWNED,
         **({"season": SEASONS[n]} if n in SEASONS else {}),
         **({"closes": CLOSES[n]} if n in CLOSES else {}), **({"opens": OPENS[n]} if n in OPENS else {})}
        for n, k, c, cu, a, at, w in places],
        "breweries": [b for b in breweries if b["drive_min"] <= TRAIL_MAX_MIN]}
    for h in hike_ids:
        hikes[h] = key

out = {"note": "Hand-picked places to eat after a hike, by trailhead area. Checked October 2026; "
               "drive times are rough estimates from the area's main trailhead. breweries lists the NH Brewers Association "
               f"(nhbrewers.org) member breweries within about {TRAIL_MAX_MIN} minutes; beer_trail marks those in "
               "the NH Beer Trail program.",
       "areas": areas, "hikes": hikes}
OUT = Path(__file__).resolve().parent.parent / "frontend" / "data" / "food-picks.json"
OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
for key, a in areas.items():
    print(key, [(p["name"], p["drive_min"]) for p in a["picks"]])
    print("  breweries:", [(b["name"], b["drive_min"], "trail" if b["beer_trail"] else "member",
                            "on the way" if b["on_the_way"] else "") for b in a["breweries"]])
towns = {a.split(", ")[-2] for _, a, _ in BEER_TRAIL + MEMBERS}
assert not TRAIL_NAMES & {n for n, _, _ in MEMBERS}, "a brewery is listed both on the trail and as a member only"
print("on-the-way towns with no brewery:", {k: t - towns for k, t in ON_THE_WAY.items() if t - towns})
missing = {p["name"] for a in areas.values() for p in a["picks"] if p["choice"] == "beer" and p["kind"] in ("Brewery", "Brewpub")} - TRAIL_NAMES
print("breweries in picks that aren't on the trail list:", missing or "none")
