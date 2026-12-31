"""Match Trips.

Inputs: a table of trips, and layers of shapes: places, each with its name in
the column place, and what asks for trips, each row with the name of its query
in the column query. A shape asks for the trips with an end in it, at the end
that counts says, and a line for those from its start to its end. The widgets
name the trips' columns. Returns `trips`, each with the place it starts in and
the one it ends in, `matches`, a row for each trip that a query takes, and
`queries`, a row for each query.
"""

from match_trips import match_trips

return match_trips(input_0, input_1, trip=[!! trip !!], start=[!! start !!], end=[!! end !!])
