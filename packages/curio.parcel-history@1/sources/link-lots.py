"""Link Lots Across Years.

Input: a table with a row for each lot and year, and the lot's shape in that
year. The widgets name its columns for the number, the year and the block, and
set how much two lots must share to be linked and how far an outline may move
and still be the same. Returns `lots`, the same rows with what became of each
one, and `links`, a row for each link between two years.
"""

from parcel_history import link_lots

return link_lots(
    input_0,
    number=[!! number !!], year=[!! year !!], block=[!! block !!],
    least_share=float([!! least_share !!]),
    tolerance=float([!! tolerance !!]),
    same_area=float([!! same_area !!]),
)
