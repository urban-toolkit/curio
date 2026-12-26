"""SAM 3 through a collection's videos: the frames it looks at, the objects it
follows from frame to frame, the overlay it writes of each video, and the table
of every object's track it hands on beside the videos.

Track Objects calls :func:`track_objects`, with its settings and Curio's
plumbing: the model ``curio_load_model("model.curio.sam3")`` gives, whose
``path`` is the folder of SAM 3's weights, and ``curio_derived_file``, which
says where a file made from a collection's video is kept and served. It reads
each video's frames with Media's ``read_video_frames`` (``curio.media@1``,
which the package names in ``dependencies.packages``).

Its SAM 3 is Transformers' video model with two corrections
(:class:`Sam3VideoModel`): it cleans its masks as SAM 3 does, on any device
and with no library more, and never asks the Hugging Face Hub for code nor
runs code fetched from there, where Transformers cleans them only with the
kernels library's cv-utils, compiled code it fetches from the Hub, which an
isolated run or a stack without internet access cannot fetch and which has
no build for this torch; and on a frame where SAM 3 drops an object that
showed up for a moment, each other object keeps its own mask and score.
"""

import colorsys
import contextlib
import datetime
import math
import sys
import threading
from dataclasses import dataclass
from fractions import Fraction

import av
import geopandas as gpd
import numpy as np
import pandas as pd
import torch
from PIL import Image, ImageDraw
from transformers import Sam3VideoModel as TransformersSam3VideoModel, Sam3VideoProcessor

from media_collections import read_video_frames

__all__ = ["track_objects"]

#: A video's own columns that describe its file, which the overlay's replace.
PER_FILE = frozenset({
    "file_id", "relpath", "name", "ext", "kind", "bytes", "mtime", "duration_s", "fps", "codec",
    "width", "height", "path", "thumbnail", "image_url", "audio_url", "probe_error", "geometry",
})
#: The columns of the tracks that name each object's video, first.
VIDEO_COLUMNS = ["video_file_id", "video"]
#: The columns of the tracks, one row per object, after its video's.
TRACK_COLUMNS = ["object_id", "label", "start_s", "end_s", "frames", "largest_share", "mean_score"]
#: The overlay's time base: each of its frames plays at its own time in the
#: video, to the millisecond.
MILLISECOND = Fraction(1, 1000)
#: What SAM 3 reads again of an object at a frame before the one it looks at:
#: its memory there, and its pointer.
MEMORY = ("maskmem_features", "maskmem_pos_enc")
POINTER = "object_pointer"


@dataclass(frozen=True)
class _Run:
    """SAM 3, loaded once, and what one call asked of it."""

    processor: object
    sam3: object
    device: str
    dtype: object
    labels: list
    colors: dict
    every_seconds: float
    forget_seconds: object
    from_seconds: float
    width: int
    derived_file: object


def track_objects(media, model, derived_file, *, labels, every_seconds=0.5, forget_seconds=10, from_seconds=0,
                  to_seconds=None, max_frames=450, width=960, max_seconds=None):
    """Follow what *labels* name, such as curb ramp or traffic cone, through
    each video of a collection with SAM 3: each video comes back as its
    overlay, its frames with each object's mask and id drawn, which Simple View
    plays, with a count of the objects of each label, and every object it
    followed comes back as a row of a second table, its track.

    *media* is a collection's rows, as ``curio_load_collection`` returns them;
    rows that are not videos are left out. *model* is SAM 3 as
    ``curio_load_model("model.curio.sam3")`` gives it, and *derived_file* is
    ``curio_derived_file``. SAM 3 looks at one frame every *every_seconds*,
    from *from_seconds* to *to_seconds* (None: the video's end), read at most
    *width* wide, and follows each object it finds from frame to frame under
    one id. It lets go of an object it has not seen for *forget_seconds*
    (None: it follows every object to the part's end): the object's track ends
    where it was last seen, and an object that comes back is found again, as a
    new object with a new id. A part of a video that needs more than
    *max_frames* frames, one every *every_seconds*, stops the call before SAM 3
    loads, as do empty *labels* and a video not on this machine. So does
    *max_seconds*, the limit in seconds of a node's code older than
    *max_frames*, with the lines of that code to change.

    It returns the two tables as one dict, ``{"videos": ..., "tracks": ...}``,
    whose keys a chip names, as ``[!! input_0:tracks !!]``. ``videos`` has one
    row per video, which keeps the video's own columns, its overlay's
    (``file_id``, ``path``, ``thumbnail``, ``image_url``, ``duration_s``,
    ``fps``, ``width``, ``height``), and adds ``video_file_id``, ``t_s`` (where
    the overlay starts in the video) and a ``<label>_objects`` count for each
    label, spaces written as ``_``. ``tracks`` has one row per object of every
    video, with ``video_file_id``, ``video``, ``object_id``, ``label``,
    ``start_s`` and ``end_s`` (in seconds from the video's start), ``frames``,
    ``largest_share`` and ``mean_score``. A video's overlay is named after the
    video and where its part starts, in the folder of the node's run: each run
    writes in a folder of its own, so runs that ask other labels, frames,
    forgetting, part or width of a video keep overlays of their own.
    """
    if max_seconds is not None:
        raise ValueError(
            "MAX_SECONDS is gone: Track Objects counts the frames a run looks at. In the node's code, replace "
            f"MAX_SECONDS = {max_seconds!r} with MAX_FRAMES = 450, and max_seconds=MAX_SECONDS with "
            "max_frames=MAX_FRAMES"
        )
    if not labels:
        raise ValueError("labels is empty: name at least one thing to look for")
    if max_frames < 1:
        raise ValueError(f"max_frames is {max_frames}: a run looks at one frame at least, so set it to 1 or more")
    videos = [video for _, video in media[media["kind"] == "video"].iterrows()]
    ends = [_part_end(video, from_seconds, to_seconds, every_seconds, max_frames) for video in videos]
    rows, tables = [], []
    if videos:
        device, dtype = _device()
        run = _Run(
            processor=Sam3VideoProcessor.from_pretrained(model.path, local_files_only=True),
            sam3=_pretrained(Sam3VideoModel, model.path, local_files_only=True, dtype=dtype).to(device).eval(),
            device=device, dtype=dtype, labels=list(labels), colors=_colors(labels),
            every_seconds=every_seconds, forget_seconds=forget_seconds, from_seconds=from_seconds, width=width,
            derived_file=derived_file,
        )
        for video, end in zip(videos, ends):
            row, table = _track(run, video, end)
            rows.append(row)
            tables.append(table)
    result = pd.DataFrame(rows)
    if isinstance(media, gpd.GeoDataFrame) and rows:
        geometries = [video["geometry"] if "geometry" in video.index else None for video in videos]
        result = gpd.GeoDataFrame(result, geometry=geometries, crs=media.crs)
    # A video SAM 3 followed no object through adds no track; with no track
    # at all, the table still has its columns, which the next node's header
    # lists.
    found = [table for table in tables if not table.empty]
    tracks = pd.concat(found, ignore_index=True) if found else pd.DataFrame(columns=VIDEO_COLUMNS + TRACK_COLUMNS)
    return {"videos": result, "tracks": tracks}


def _device():
    """``(device, dtype)``: CUDA in bfloat16, else Apple's MPS, else the CPU, in float32."""
    if torch.cuda.is_available():
        return "cuda", torch.bfloat16
    if torch.backends.mps.is_available():
        return "mps", torch.float32
    return "cpu", torch.float32


def _pretrained(model_class, path, **options):
    """``model_class.from_pretrained(path, **options)``, with Transformers'
    progress bars off while it loads and on again after, when they were on.

    Transformers draws a bar as it reads a checkpoint's weights, and a run
    keeps what goes to stderr as its node's output, where the bar took a line
    more or fewer from run to run, as the load went faster or slower. A bar a
    node's code draws, with tqdm or with Transformers once the load is over,
    shows as before. Where Transformers' switch cannot be imported, the load
    goes through all the same."""
    try:
        from transformers.utils import logging as transformers_logging
    except ImportError:
        return model_class.from_pretrained(path, **options)

    bars_were_on = transformers_logging.is_progress_bar_enabled()
    if bars_were_on:
        transformers_logging.disable_progress_bar()
    try:
        return model_class.from_pretrained(path, **options)
    finally:
        if bars_were_on:
            transformers_logging.enable_progress_bar()


def _colors(labels):
    """Each label's color, spread around the hue circle."""
    return {
        label: tuple(int(255 * c) for c in colorsys.hsv_to_rgb(index / len(labels), 0.85, 1.0))
        for index, label in enumerate(labels)
    }


def _length_of(container, stream):
    """The video's length in seconds, or None when its file does not say."""
    if stream.duration is not None:
        return float(stream.duration * stream.time_base)
    if container.duration is not None:
        return container.duration / 1_000_000
    return None


def _seconds(value):
    """*value*, a time in seconds, as a message writes it: to the millisecond,
    with no trailing zeros."""
    return f"{value:.3f}".rstrip("0").rstrip(".")


def _part_end(video, from_seconds, to_seconds, every_seconds, max_frames):
    """Where the part of *video* to track ends, in seconds, once it is checked
    with no frame read: the file is on this machine, its end is known, and the
    part needs no more than *max_frames* frames, one every *every_seconds*.

    The frames a part needs are :func:`_frames_needed`'s, the most Media's
    ``read_video_frames`` reads for it (:func:`_looked_at`)."""
    if not isinstance(video["path"], str) or not video["path"]:
        raise ValueError(f"{video['relpath']} is not on this machine yet; cache the collection's files first")
    end = to_seconds
    if end is None:
        with av.open(video["path"]) as container:
            end = _length_of(container, container.streams.video[0])
    if end is None:
        raise ValueError(f"{video['relpath']} does not say how long it is: set TO_SECONDS to where to stop")
    frames = _frames_needed(from_seconds, end, every_seconds)
    if frames > max_frames:
        # What fits: the gap, in tenths of a second, at which the whole part
        # needs max_frames frames at most, and the part's first max_frames
        # steps, to the millisecond (the 1e-6 is for float rounding).
        every = math.ceil((end - from_seconds) / max_frames * 10) / 10
        shorter = math.floor((from_seconds + max_frames * every_seconds) * 1000 + 1e-6) / 1000
        raise ValueError(
            f"{video['relpath']}: Track Objects looks at {max_frames} frames of a video at most in one run, "
            f"and {_seconds(from_seconds)} to {_seconds(end)} s at a frame every {every_seconds:g} s is {frames} "
            f"frames; raise every_seconds to {every:g} or more, or set from_seconds and TO_SECONDS to a shorter "
            f"part, such as {_seconds(from_seconds)} and {_seconds(shorter)}"
        )
    return end


def _frames_needed(from_seconds, end, every_seconds):
    """How many frames the part from *from_seconds* to *end* needs, one every
    *every_seconds*: one for each step from *from_seconds* up to *end*, never
    the step at *end*, ceil(W / every_seconds) of a part of W seconds (the
    1e-9 is for float rounding), and one for a part of no length. Media's
    ``read_video_frames`` reads one frame for each of those steps, or fewer
    when the video's frames come further apart than *every_seconds* or the
    part runs past the video's end."""
    if end > from_seconds:
        return math.ceil((end - from_seconds) / every_seconds - 1e-9)
    return int(end == from_seconds)


def _looked_at(run, video, end):
    """The frames SAM 3 looks at in *video*, as images, and their times in
    seconds: those Media's ``read_video_frames`` reads one every
    *every_seconds* from *from_seconds* up to *end*, at most *width* wide. A
    part with no frame stops the call."""
    frames, times = [], []
    read = read_video_frames(video["path"], every_seconds=run.every_seconds, from_seconds=run.from_seconds,
                             to_seconds=end, width=run.width, pixel_format="rgb24")
    with contextlib.closing(read):
        for at, frame in read:
            frames.append(frame.to_image())
            times.append(round(at, 3))
    if not frames:
        raise ValueError(f"{video['relpath']} has no frames from {run.from_seconds} to {end} s")
    return frames, times


def _draw(run, image, found, label_of):
    """The frame with each object's mask, box, label and id drawn on it."""
    pixels = np.asarray(image, dtype=np.float32)
    for object_id, mask in zip(found["object_ids"].tolist(), found["masks"].cpu().numpy()):
        pixels[mask] = pixels[mask] * 0.45 + np.array(run.colors[label_of[object_id]]) * 0.55
    picture = Image.fromarray(pixels.astype(np.uint8))
    pen = ImageDraw.Draw(picture)
    for object_id, box in zip(found["object_ids"].tolist(), found["boxes"].tolist()):
        color = run.colors[label_of[object_id]]
        pen.rectangle(box, outline=color, width=2)
        pen.text((box[0] + 3, box[1] + 2), f"{label_of[object_id]} {object_id}", fill=color)
    return picture


class Sam3VideoModel(TransformersSam3VideoModel):
    """SAM 3's video model as Transformers has it, with SAM 3's clean-up of
    its masks, and with each object's own mask and score on the frames where
    SAM 3 drops an object that showed up for a moment.

    SAM 3 cleans what it finds in each frame: of the detections of a label
    that overlap, by a mask IoU above ``det_nms_thresh`` (0.1), it keeps the
    one it scores highest (:meth:`run_detection`); and in each mask it fills
    the holes and removes the specks of ``fill_hole_area`` pixels or fewer
    (16) of the low-resolution mask, a speck only where it is under half the
    mask's area, both in the masks it follows objects with
    (:meth:`run_tracker_propagation`) and in those of the objects it takes
    from the frame's detections (:meth:`build_outputs`). Transformers does
    this only with the kernels library's cv-utils, fetched from the Hugging
    Face Hub, which has no build for the image's torch and none for a CPU,
    and an isolated run cannot fetch it; without it, it kept every detection
    and every hole and speck. Here it is done in torch, as cv-utils does it,
    and while SAM 3 works through a frame Transformers neither asks the Hub
    for the library's code nor runs any it fetched before
    (:func:`_setting_aside_the_kernels_library`).

    SAM 3's tracker gives each frame a mask and a score for each object it
    follows as the frame starts, in order. Transformers drops the objects the
    frame rules out before it pairs those masks and scores with the objects
    it follows, so each object after one dropped got the mask and score of
    the object before it, for that frame. Here SAM 3 drops them once the
    frame's masks and scores are paired, as SAM 3's own code pairs them with
    the objects it followed as the frame started, and the frame's output
    leaves the objects dropped out, as Transformers' does."""

    def run_detection(self, inference_session, vision_embeds):
        """Each label's detections, as Transformers finds them, without those
        a detection of the label it scores higher overlaps by a mask IoU
        above ``det_nms_thresh`` (:func:`_kept_by_nms`)."""
        found = super().run_detection(inference_session=inference_session, vision_embeds=vision_embeds)
        if self.det_nms_thresh > 0.0:
            for prompt_id, detections in found.items():
                kept = _kept_by_nms(detections["scores"], detections["mask"], self.det_nms_thresh)
                found[prompt_id] = {key: value[kept] for key, value in detections.items()}
        return found

    def run_tracker_propagation(self, inference_session, frame_idx, reverse):
        """The masks of the objects SAM 3 follows, as its tracker makes them
        for the frame, cleaned (:func:`_cleaned`), with their scores."""
        masks, scores = super().run_tracker_propagation(
            inference_session=inference_session, frame_idx=frame_idx, reverse=reverse,
        )
        if masks.shape[0]:
            masks = _cleaned(masks.unsqueeze(1), self.fill_hole_area).squeeze(1)
        return masks, scores

    def build_outputs(self, inference_session, det_out, tracker_low_res_masks_global, tracker_update_plan,
                      reconditioned_obj_ids=None):
        """The frame's masks, with those of the objects SAM 3 takes from the
        frame's detections cleaned (:func:`_cleaned`), as the masks it follows
        objects with are."""
        masks = super().build_outputs(
            inference_session=inference_session, det_out=det_out,
            tracker_low_res_masks_global=tracker_low_res_masks_global, tracker_update_plan=tracker_update_plan,
            reconditioned_obj_ids=reconditioned_obj_ids,
        )
        new = [object_id for object_id in tracker_update_plan["new_det_obj_ids"] if object_id in masks]
        if new:
            cleaned = _cleaned(torch.stack([masks[object_id] for object_id in new]), self.fill_hole_area)
            masks.update(zip(new, cleaned))
        return masks

    def run_tracker_update_execution_phase(self, inference_session, frame_idx, det_out, tracker_update_plan,
                                           reverse=False):
        """Take in the frame's new objects, and drop none yet: the frame's
        masks and scores are still to be paired with their objects
        (:meth:`_det_track_one_frame`)."""
        keeping = {**tracker_update_plan, "obj_ids_newly_removed": set()}
        return super().run_tracker_update_execution_phase(
            inference_session=inference_session, frame_idx=frame_idx, det_out=det_out,
            tracker_update_plan=keeping, reverse=reverse,
        )

    def _det_track_one_frame(self, inference_session, frame_idx, reverse, streaming=False):
        """SAM 3 through one frame, each of its masks and scores paired with
        its own object; then the objects SAM 3 no longer follows are dropped,
        as Transformers drops them before it pairs them, and left out of the
        frame's masks. Transformers works through the frame as if it had found
        no kernels library, whatever it found before
        (:func:`_setting_aside_the_kernels_library`)."""
        with _setting_aside_the_kernels_library():
            masks, scores, metadata, tracker_scores = super()._det_track_one_frame(
                inference_session=inference_session, frame_idx=frame_idx, reverse=reverse, streaming=streaming,
            )
        following = set(metadata["obj_ids"])
        for object_id in [object_id for object_id in inference_session.obj_ids if object_id not in following]:
            inference_session.remove_object(object_id, strict=False)
            masks.pop(object_id, None)
        return masks, scores, metadata, tracker_scores


#: What :class:`_KernelsFlag` keeps where Transformers' module has no flag of
#: the kernels library.
_NO_FLAG = object()
#: The attribute of Transformers' SAM 3 video module that holds the process's
#: one :class:`_KernelsFlag`, beside the flag it guards. It is Curio's, which
#: Transformers neither sets nor reads; every copy of this module takes the
#: one the first copy made, with that copy's methods.
_KERNELS_FLAG_ATTRIBUTE = "_curio_sam3_tracking_kernels_flag"


class _KernelsFlag:
    """Transformers' flag of the kernels library, ``cv_utils_kernel`` of its
    SAM 3 video module, as this module's guards hold it set aside
    (:func:`_without_the_kernels_library` around a run,
    :func:`_setting_aside_the_kernels_library` around a frame), on as many
    threads at once as node code runs SAM 3 on.

    The process has one, kept on Transformers' module beside the flag
    (:func:`_kernels_flag`), which the guards of every copy of this module
    share. Each run of a node imports a copy of its own and drops it at its
    end, while the flag stays the one of Transformers' module: a thread that
    a node's code leaves running may hold a guard of its run's copy while the
    next run's copy holds its own.

    Under one lock, the first guard in keeps what the flag holds and sets it
    to False, "looked and found none", and the last guard out puts back what
    it held, or takes the flag away again where Transformers' module had
    none. A guard that comes out while another is still in changes nothing:
    had it put back what it found, a frame still running on another thread
    would find the flag at None, on which Transformers asks the Hugging Face
    Hub for cv-utils, or holding a cv-utils fetched from there, which it
    runs.

    Another thread may store a value in the flag while the guards hold it: a
    lookup of Transformers' own SAM 3 that began before the first guard went
    in stores the cv-utils it fetched. A guard that goes in then finds the
    flag no longer False: it sets it to False again, and keeps what it found
    as what the last guard out puts back. What no module can close: a frame
    already in reads a value another thread stores until the next guard goes
    in. A value stored after the last guard went in is not kept: the last
    guard out puts back what the flag held before. And Transformers' own
    SAM 3, run on another thread while any of these guards holds, skips its
    clean-up, as it finds the flag at False."""

    def __init__(self, transformers_module):
        self._module = transformers_module
        self._lock = threading.Lock()
        self._holders = 0
        self._held = None

    def hold(self, unless_looked=False):
        """Go in, and say whether the guard did: the flag reads False until
        the last guard comes out. With *unless_looked*, a guard goes in only
        where Transformers had not looked for the library yet: as the flag
        was before the first guard went in, or as another thread's lookup
        stored it since."""
        with self._lock:
            found = vars(self._module).get("cv_utils_kernel", _NO_FLAG)
            if self._holders and found is not False:
                # Another thread stored it while the guards held the flag.
                self._held = found
                self._module.cv_utils_kernel = False
            held = self._held if self._holders else found
            if unless_looked and held is not None:
                return False
            if not self._holders:
                self._held = held
                self._module.cv_utils_kernel = False
            self._holders += 1
            return True

    def let_go(self):
        """Come out; the last guard out puts back what the flag held."""
        with self._lock:
            self._holders -= 1
            if self._holders:
                return
            held, self._held = self._held, None
            if held is _NO_FLAG:
                vars(self._module).pop("cv_utils_kernel", None)
            else:
                self._module.cv_utils_kernel = held


def _kernels_flag():
    """The process's one :class:`_KernelsFlag`, on Transformers' SAM 3 video
    module beside the flag it guards, which the guards of every copy of this
    module share. The first guard in makes it: ``setdefault`` keeps the first
    one made, should two copies each make one at once."""
    transformers_module = sys.modules[TransformersSam3VideoModel.__module__]
    shared = vars(transformers_module)
    flag = shared.get(_KERNELS_FLAG_ATTRIBUTE)
    if flag is None:
        flag = shared.setdefault(_KERNELS_FLAG_ATTRIBUTE, _KernelsFlag(transformers_module))
    return flag


@contextlib.contextmanager
def _without_the_kernels_library():
    """While the block runs, have Transformers' SAM 3 go on as if it had
    looked for the kernels library and found none, unless it has looked
    already: :class:`Sam3VideoModel` cleans the masks itself, and Transformers
    would otherwise look for the library on the Hugging Face Hub at the first
    frame, then say on each run that the clean-up is skipped.

    Transformers keeps what it found in a flag of its module, which the block
    holds set aside only when Transformers has not looked yet, as the flag
    was before any of the guards of this module's copies went in, or as
    another thread's lookup stored it since, and lets go of once it ends,
    whether it returns or raises (:class:`_KernelsFlag`). A node runs in a
    process the nodes after it may share, as the sandbox's without isolation,
    and a later run of Transformers' own SAM 3 there looks for the library as
    in a fresh process."""
    flag = _kernels_flag()
    holding = flag.hold(unless_looked=True)
    try:
        yield
    finally:
        if holding:
            flag.let_go()


@contextlib.contextmanager
def _setting_aside_the_kernels_library():
    """While the block runs, have Transformers' SAM 3 go on as if it had
    looked for the kernels library and found none, whatever it found before:
    :class:`Sam3VideoModel` holds the block around each frame's work
    (:meth:`Sam3VideoModel._det_track_one_frame`), where all of SAM 3's
    clean-up runs, so it never asks the Hugging Face Hub for the library's
    cv-utils, nor runs a cv-utils fetched from there, wherever it is run from.

    Transformers 5.25 and later require the library, and Transformers' SAM 3
    asks the Hub for cv-utils at its first clean-up unless its flag says it
    looked already. Neither ``USE_HUB_KERNELS`` nor ``HF_HUB_OFFLINE`` stops
    that: the one does not reach this lookup, and with the other the library
    loads whatever cv-utils its cache holds. And a node runs in a process the
    nodes after it may share, as the sandbox's without isolation, where a run
    of Transformers' own SAM 3 may have fetched cv-utils already. So the block
    holds the flag set aside whatever it held, and lets go of it once it
    ends, whether it returns or raises: the flag is as it was again once the
    last of the guards of this module's copies, on any thread, comes out
    (:class:`_KernelsFlag`)."""
    flag = _kernels_flag()
    flag.hold()
    try:
        yield
    finally:
        flag.let_go()


def _kept_by_nms(scores, masks, iou_threshold):
    """Which of a label's detections SAM 3 keeps, in their order: from the
    highest score down, of equal scores the earlier first, each detection kept
    drops those its mask overlaps by an IoU above *iou_threshold*. The IoU is
    Transformers' ``mask_iou`` of the masks above 0, compared in float64, as
    cv-utils' ``generic_nms`` compares it."""
    count = scores.shape[0]
    if count < 2:
        return torch.ones(count, dtype=torch.bool, device=scores.device)
    # Pixel counts are whole numbers, exact in float64; MPS has no float64.
    device = torch.device("cpu") if masks.device.type == "mps" else masks.device
    binary = (masks > 0).flatten(1).to(device).double()
    shared = binary @ binary.T
    area = binary.sum(1)
    union = area[:, None] + area[None, :] - shared
    ious = shared.float() / union.float().clamp(min=1)
    over = (ious.double() > iou_threshold).cpu().numpy()
    order = torch.sort(scores.float(), descending=True, stable=True).indices.tolist()
    kept, dropped = np.zeros(count, dtype=bool), np.zeros(count, dtype=bool)
    for index in order:
        if not dropped[index]:
            kept[index] = True
            dropped |= over[index]
    return torch.from_numpy(kept).to(scores.device)


def _cleaned(masks, max_area):
    """*masks*, ``(N, 1, H, W)`` mask scores, cleaned as SAM 3 cleans them
    (Transformers' ``fill_holes_in_mask_scores``): each hole, a region of
    pixels at or below 0 of *max_area* pixels or fewer, is filled with 0.1;
    then each speck, a region of pixels above 0 of *max_area* pixels or fewer
    and of at most half the mask's pixels above 0, is set to -0.1. Regions
    are 8-connected, as cv-utils' ``cc_2d`` finds them."""
    if max_area <= 0 or not masks.shape[0]:
        return masks
    background = masks <= 0
    masks = torch.where(background & (_areas_up_to(background, max_area) <= max_area), 0.1, masks)
    foreground = masks > 0
    allowed = foreground.sum(dim=(2, 3), keepdim=True, dtype=torch.int32).floor_divide(2).clamp(max=max_area)
    return torch.where(foreground & (_areas_up_to(foreground, max_area) <= allowed), -0.1, masks)


def _areas_up_to(members, limit):
    """For each pixel of *members*, ``(N, 1, H, W)`` booleans, how many
    pixels its 8-connected region of members has, where that is *limit* or
    fewer, and ``limit + 1`` where it is more; 0 outside *members*.

    Each member takes the lowest index among the members around it, *limit*
    times. A region of *limit* pixels or fewer is fewer steps across than
    that, so all of it then holds one index, which no other region holds. A
    larger region holds one index only if all of it does, and its count says
    it is larger, or several, two of them side by side. So a region is
    counted by its index where no member holding it is beside one holding
    another."""
    count, _, height, width = members.shape
    pixels = height * width
    # Indexes in float32, which max pooling takes: exact up to 2^24 pixels.
    outside = float(pixels)
    labels = torch.where(
        members, torch.arange(pixels, device=members.device, dtype=torch.float32).view(1, 1, height, width), outside,
    )
    for _ in range(limit):
        labels = torch.where(members, -torch.nn.functional.max_pool2d(-labels, 3, stride=1, padding=1), outside)
    lowest = -torch.nn.functional.max_pool2d(-labels, 3, stride=1, padding=1)
    highest = torch.nn.functional.max_pool2d(torch.where(members, labels, -1.0), 3, stride=1, padding=1)
    beside_another = members & ((lowest != labels) | (highest != labels))
    keys = labels.long() + torch.arange(count, device=members.device).view(count, 1, 1, 1) * pixels
    keys = keys.clamp(max=count * pixels - 1)
    sizes = torch.bincount(keys[members], minlength=count * pixels)
    opened = torch.bincount(keys[beside_another], minlength=count * pixels)
    areas = torch.where(opened[keys] > 0, limit + 1, sizes[keys].clamp(max=limit + 1))
    return torch.where(members, areas, 0)


class _Frames:
    """The frames of a SAM 3 session, as SAM 3 asks for them: each is made
    ready, as a session handed the whole video makes it, only when SAM 3 comes
    to it, and none is kept. The session still counts every frame of the part,
    since SAM 3 reads how many there are to know how far back to look."""

    def __init__(self, run, frames):
        self._run = run
        self._frames = frames
        #: The last frame SAM 3 has looked at.
        self.latest = -1

    def __len__(self):
        return len(self._frames)

    def __getitem__(self, index):
        self.latest = max(self.latest, index)
        ready = self._run.processor.video_processor(
            videos=[self._frames[index]], device=self._run.device, return_tensors="pt",
        )
        return ready.pixel_values_videos[0][0].to(self._run.device, dtype=self._run.dtype)


def _follow(run, frames, let_go_after=None):
    """SAM 3 through *frames*, in order: each frame's index, with what SAM 3
    found in it, as ``postprocess_outputs`` gives it.

    SAM 3 runs as over a whole video, and holds a frame back until it has seen
    a few after it. It is handed one frame at a time, and after each frame it
    forgets what it never reads again (:func:`_forget`), so what it holds grows
    with the objects it follows, not with the frames, and the memory the frame
    used goes back to the device (:func:`_give_back`). With *let_go_after*, a
    number of frames, it also lets go between two frames of each object it has
    not shown in the last *let_go_after* frames (:class:`_Sightings`), so the
    objects it follows stop adding up over a long video. While it runs, until
    the generator ends or is closed, Transformers does not look for the
    kernels library (:func:`_without_the_kernels_library`); :func:`_track`
    closes it on every way out of its loop."""
    seen = _Frames(run, frames)
    session = run.processor.init_video_session(inference_device=run.device, dtype=run.dtype)
    session.processed_frames = seen
    # The size masks are drawn at, as a session handed the whole video has it.
    session.video_width, session.video_height = frames[0].size
    run.processor.add_text_prompt(session, run.labels)
    sightings = None if let_go_after is None else _Sightings(session)
    hook = None if sightings is None else run.sam3.register_forward_hook(sightings.note)
    try:
        with _without_the_kernels_library():
            for output in run.sam3.propagate_in_video_iterator(inference_session=session):
                found = run.processor.postprocess_outputs(session, output)
                _forget(session, seen.latest, run.sam3.tracker_model)
                # Once SAM 3 has looked at the last frame, it has no frame left
                # to follow an object through.
                if sightings is not None and seen.latest < len(frames) - 1:
                    sightings.let_go(seen.latest - let_go_after, output.frame_idx)
                _give_back(run.device)
                yield output.frame_idx, found
    finally:
        if hook is not None:
            hook.remove()


class _Sightings:
    """The last frame SAM 3 showed each object it follows at, to let go of an
    object it has not seen for a while.

    SAM 3 holds each frame's output back until it has seen a few frames after
    it, so the frames an object is shown at are noted from each frame's output
    as SAM 3 makes it (:meth:`note`, a forward hook of SAM 3), not from the
    outputs it hands back: an object shown again in a frame SAM 3 still holds
    back is seen."""

    def __init__(self, session):
        self._session = session
        #: Each object SAM 3 follows: the last frame it was shown at.
        self.last = {}
        #: Each object let go that an output SAM 3 holds back shows: the id of
        #: its label's prompt, and the last frame it was shown at.
        self._held = {}

    def note(self, _sam3, _args, output):
        """Note the objects SAM 3's *output* of a frame shows: each with a mask
        SAM 3 does not hide there, and each new object, at the frame SAM 3
        found it. And put back the labels of the objects let go that outputs
        SAM 3 holds back show: dropping the last object it follows, SAM 3
        clears every label."""
        self._session.obj_id_to_prompt_id.update({object_id: label for object_id, (label, _) in self._held.items()})
        masks = output.obj_id_to_mask
        if not masks:
            return
        hidden = output.suppressed_obj_ids or ()
        has_mask = torch.stack([(mask > 0).any() for mask in masks.values()]).tolist()
        for object_id, shown in zip(masks, has_mask):
            if (shown and object_id not in hidden) or object_id not in self.last:
                self.last[object_id] = output.frame_idx

    def let_go(self, before, handed_back):
        """Let go of each object SAM 3 follows and last showed at frame
        *before* or earlier, as SAM 3 removes an object it drops
        (``remove_object``), and drop the entries SAM 3 keeps of it to decide
        whether to drop an object, which it copies at every frame. SAM 3 has
        handed back its outputs up to frame *handed_back*; those it still holds
        back show the object as it was, so its label stays until they are
        handed back."""
        session = self._session
        for object_id in [held for held, (_, last) in self._held.items() if last <= handed_back]:
            del self._held[object_id]
            session.obj_id_to_prompt_id.pop(object_id, None)
        last = {object_id: self.last[object_id] for object_id in session.obj_ids if object_id in self.last}
        gone = {object_id: frame for object_id, frame in last.items() if frame <= before}
        self.last = {object_id: frame for object_id, frame in last.items() if frame > before}
        if not gone:
            return
        for object_id, frame in gone.items():
            if frame > handed_back:
                self._held[object_id] = (session.obj_id_to_prompt_id[object_id], frame)
            session.remove_object(object_id)
        # Removing the last object SAM 3 follows clears every label, those
        # still held among them.
        session.obj_id_to_prompt_id.update({object_id: label for object_id, (label, _) in self._held.items()})
        for kept in (session.obj_first_frame_idx, session.unmatched_frame_inds, session.trk_keep_alive):
            for object_id in gone:
                kept.pop(object_id, None)
        # A pair goes with both its objects' first frames, which SAM 3 reads
        # for each pair it keeps.
        pairs = session.overlap_pair_to_frame_inds
        for pair in [pair for pair in pairs if not gone.keys().isdisjoint(pair)]:
            del pairs[pair]
        # The latest output's scores are the session's own dict: a new dict
        # leaves them as they were.
        session.obj_id_to_score = {
            object_id: score for object_id, score in session.obj_id_to_score.items() if object_id not in gone
        }


def _give_back(device):
    """Give the memory torch keeps on *device* for tensors to come, and no
    tensor uses, back to the device. Each frame's work asks for more than the
    frame before as SAM 3 follows more objects, so what torch kept from one
    frame does not fit the next, and it would stay held from the device's other
    users."""
    if device == "cuda":
        torch.cuda.empty_cache()
    elif device == "mps":
        torch.mps.empty_cache()


def _forget(session, latest, tracker):
    """Drop from a SAM 3 *session* what SAM 3 never reads again once it has
    looked at frame *latest*.

    Of the frames before the one it looks at, SAM 3 reads only an object's
    memory (:data:`MEMORY`) of the last ``num_maskmem - 1`` frames and of its
    last ``max_cond_frame_num`` conditioning frames, where SAM 3 took the
    object from a detection; and the object's pointer (:data:`POINTER`) of the
    last ``max_object_pointers_in_encoder - 1`` frames and of every
    conditioning frame. Of a past frame it never reads again the object's
    masks and scores, the mask it was found with, or the frame's scores and
    suppressed objects. An object's memory of a frame is a slice of all the
    objects' at that frame, so a memory kept after the others' is copied out of
    it."""
    memory_after = latest - (tracker.num_maskmem - 1)
    pointer_after = latest - (tracker.config.max_object_pointers_in_encoder - 1)
    recent = tracker.config.max_cond_frame_num
    for outputs in session.output_dict_per_obj.values():
        tracked, conditioning = outputs["non_cond_frame_outputs"], outputs["cond_frame_outputs"]
        for frame in [frame for frame in tracked if frame <= min(memory_after, pointer_after)]:
            del tracked[frame]
        for frame, output in tracked.items():
            _keep(output, memory=frame > memory_after)
        last = set(sorted(conditioning)[-recent:]) if recent >= 1 else set(conditioning)
        for frame, output in conditioning.items():
            _keep(output, memory=frame > memory_after or frame in last, alone=frame <= memory_after)
    per_frame = [*session.frames_tracked_per_obj.values(), *session.mask_inputs_per_obj.values(),
                 session.obj_id_to_tracker_score_frame_wise, session.suppressed_obj_ids]
    for frames in per_frame:
        for frame in [frame for frame in frames if frame < latest]:
            del frames[frame]


def _keep(output, *, memory, alone=False):
    """Keep of an object's *output* at a past frame only its pointer, and its
    memory when *memory*; a memory kept *alone*, after the other objects' at
    its frame, is copied out of theirs."""
    for key in [key for key in output if key != POINTER and not (memory and key in MEMORY)]:
        del output[key]
    if memory and alone:
        for key in MEMORY:
            value = output.get(key)
            if value is not None and value.untyped_storage().nbytes() > value.nbytes:
                output[key] = value.clone()


def _track(run, video, end):
    """Run SAM 3 through one video: ``(row, tracks)``, its overlay's row and
    the table of the objects it followed through it."""
    frames, times = _looked_at(run, video, end)
    start_ms = round(run.from_seconds * 1000)
    overlay = run.derived_file(video["dataset_id"], video["file_id"], start_ms, "mp4")
    width, height = frames[0].size
    # Each frame of the overlay plays at its own time in the video, from the
    # first, in milliseconds, so the overlay plays in real time whatever
    # every_seconds is; the last plays for the frames' mean gap, or for
    # every_seconds when it is the only one.
    shown = [round(1000 * (t - times[0])) for t in times]
    gaps = [later - sooner for sooner, later in zip(shown, shown[1:])]
    gaps.append(round(shown[-1] / len(gaps)) if gaps else round(1000 * run.every_seconds))
    lasting = dict(zip(shown, gaps))
    duration_s = (shown[-1] + gaps[-1]) / 1000
    # An object SAM 3 has not seen for forget_seconds is let go: so many
    # frames, at least one (the 1e-9 is for float rounding).
    let_go_after = None if run.forget_seconds is None else max(
        1, math.ceil(run.forget_seconds / run.every_seconds - 1e-9))
    tracks, label_of = {}, {}
    # H.264 in yuv420p, its index first: what browsers play as the file
    # arrives. With no B-frames each frame is written in the order it plays,
    # with how long it plays, so the file lasts duration_s.
    with av.open(overlay["path"], "w", options={"movflags": "+faststart"}) as out:
        rate = Fraction(1000 * len(frames), shown[-1] + gaps[-1]).limit_denominator(1000)
        drawn = out.add_stream("h264", rate=rate)
        context = drawn.codec_context
        context.width, context.height, context.pix_fmt = width, height, "yuv420p"
        context.time_base = MILLISECOND
        context.max_b_frames = 0
        # SAM 3 holds each frame back until it has seen a few after it, so it
        # can drop an object that was never really there. _follow's generator
        # holds the run's guard of the kernels library: it is closed on every
        # way out of the loop, an error among them, which lets go of the guard
        # whatever else still holds the generator.
        with torch.inference_mode(), contextlib.closing(_follow(run, frames, let_go_after)) as following:
            for index, found in following:
                t_s = times[index]
                for label, ids in found["prompt_to_obj_ids"].items():
                    label_of.update({object_id: label for object_id in ids})
                shares = found["masks"].flatten(1).sum(1).cpu().numpy() / (width * height)
                for object_id, score, share in zip(found["object_ids"].tolist(), found["scores"].tolist(), shares):
                    seen = tracks.setdefault(object_id, {
                        "object_id": object_id, "label": label_of[object_id], "start_s": t_s,
                        "frames": 0, "largest_share": 0.0, "scores": [],
                    })
                    seen["end_s"] = t_s
                    seen["frames"] += 1
                    seen["largest_share"] = max(seen["largest_share"], round(float(share), 4))
                    seen["scores"].append(float(score))
                picture = av.VideoFrame.from_image(_draw(run, frames[index], found, label_of))
                picture.pts, picture.time_base = shown[index], MILLISECOND
                for packet in drawn.encode(picture):
                    packet.duration = lasting[packet.pts]
                    out.mux(packet)
        for packet in drawn.encode():
            packet.duration = lasting[packet.pts]
            out.mux(packet)
    table = pd.DataFrame([
        {**{k: v for k, v in seen.items() if k != "scores"}, "mean_score": round(float(np.mean(seen["scores"])), 4)}
        for seen in tracks.values()
    ], columns=TRACK_COLUMNS)
    table.insert(0, VIDEO_COLUMNS[0], video["file_id"])
    table.insert(1, VIDEO_COLUMNS[1], video["name"])
    row = {k: video[k] for k in video.index if k not in PER_FILE}
    taken = video.get("taken_at")
    if isinstance(taken, (pd.Timestamp, datetime.datetime)) and not pd.isna(taken):
        row["taken_at"] = taken + datetime.timedelta(seconds=times[0])
    row.update(overlay)
    row.update({
        "kind": "video", "video_file_id": video["file_id"], "name": video["name"], "t_s": times[0],
        "duration_s": duration_s, "width": width, "height": height, "fps": round(len(frames) / duration_s, 3),
    })
    for label in run.labels:
        row[label.replace(" ", "_") + "_objects"] = int((table["label"] == label).sum())
    return row, table
