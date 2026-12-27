"""Similar Pulses: which places keep the same rhythm as those in a drawn region.

Input: for each area, or each condition of one, what Find Pulses gives, with
any layers of areas beside it, such as the regions drawn in a Map Editor. For
a third one, add input_2 to the list.
Output: two tables, (pulses, beats): the pulses of every area, each with the
reference nearest to it and how far apart their beats are, which a chart
reads, and the beats of them all. The pulses in a region are the references.
The Widgets tab sets where to look for matches and which beats to compare.
The search of Urban Pulse, https://doi.org/10.1109/TVCG.2016.2598585.
"""
from activity_pulses.similar import similar_pulses

return similar_pulses([input_0, input_1], look_in=[!! look_in !!], compare_by=[!! compare_by !!])
