"""Record what Urban Pulse's two originals give on the photos Curio ships.

``pulses.json``, beside this file, holds each city's 95 pulses: the cells of
each, its rank, and its beats at the 43 time steps (24 hours, 7 weekdays from
Monday, 12 months). ``significant``, ``maximum`` and ``share``, in millionths,
are Autark's, whose peaks come from the TTK library
(urban-toolkit/autark, ``usecases/public/data/pulse`` at 12fb678011d).
``cells`` and ``first_maximum`` are the paper's first code's
(VIDA-NYU/urban-pulse at 33d839d), run here from end to end from its own
source: its C++ density step, with the small stand-ins for the Qt library
below, then its Java topology and rank steps.

The two agree on the rest, and this script writes nothing when they do not:
the same places, every significant beat, and each share within a millionth.
The first code's maxima are among Autark's: it lets no time step have more
peaks than the sparsest one before it.

Needs the network, git, a C++ compiler and a JDK (``JAVA_HOME``, or on the
path), and takes about two minutes. Recorded on 2026-12-26 with clang 21 and
Temurin 17, on macOS::

    python record_pulses.py <an empty folder>
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import geopandas as gpd
import numpy as np

HERE = Path(__file__).resolve().parent
DATASETS = HERE.parents[5] / "datasets"
AUTARK = "https://raw.githubusercontent.com/urban-toolkit/autark/12fb678011d/usecases/public/data/pulse"
FIRST_CODE = ("https://github.com/VIDA-NYU/urban-pulse.git", "33d839d364dd4da3b2fd548bc79311d18376a492")
#: Each city's dataset, its name in Autark's files, and the study's bounds: south, west, north, east.
CITIES = {
    "data.urban-pulse.new-york-photos": ("nyc", "40.6746 -74.0492 40.8941 -73.8769"),
    "data.urban-pulse.san-francisco-photos": ("sf", "37.6542 -122.534 37.8361 -122.344"),
}
#: The names of the resolutions in the first code and in Autark.
RESOLUTIONS = (("HOUR", "hour"), ("DAYOFWEEK", "dayOfWeek"), ("MONTH", "month"))

#: What the first code's PulseJNI calls, without a filter.
RUN_PULSE = """
import hope.it.works.pulse.CombinedPulse;
import hope.it.works.pulse.UrbanPulse;

public class RunPulse {
    public static void main(String[] args) {
        String[] resolutions = {"ALL", "HOUR", "DAYOFWEEK", "MONTH"};
        new UrbanPulse().computePulses(resolutions, new int[] {0, 0, 0, 0}, new int[] {1, 24, 7, 12}, args[0], "flickr", "", 2);
        new CombinedPulse().combinePulses(resolutions, args[0], "flickr", "");
    }
}
"""

#: The headers of Qt that the density step includes, each of which stands for QT below.
QT_HEADERS = ("QPointF", "QTimeZone", "QVector", "qmath.h", "QDateTime", "QFile", "QTextStream", "QDebug", "QString", "QPair", "QCoreApplication")
QT = r"""
#pragma once
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <fstream>
#include <iostream>
#include <string>
#include <utility>
#include <vector>

struct QPointF {
    double a = 0, b = 0;
    QPointF() {}
    QPointF(double x, double y) : a(x), b(y) {}
    double x() const { return a; }
    double y() const { return b; }
    void setX(double v) { a = v; }
    void setY(double v) { b = v; }
    static double dotProduct(const QPointF &p, const QPointF &q) { return p.a * q.a + p.b * q.b; }
};
inline QPointF operator+(const QPointF &p, const QPointF &q) { return QPointF(p.a + q.a, p.b + q.b); }
inline QPointF operator-(const QPointF &p, const QPointF &q) { return QPointF(p.a - q.a, p.b - q.b); }
inline QPointF operator*(const QPointF &p, double k) { return QPointF(p.a * k, p.b * k); }
inline QPointF operator/(const QPointF &p, double k) { return QPointF(p.a / k, p.b / k); }

template <class T> struct QVector {
    std::vector<T> v;
    QVector() {}
    explicit QVector(int n) : v(n) {}
    QVector(int n, const T &one) : v(n, one) {}
    int size() const { return (int)v.size(); }
    void resize(int n) { v.resize(n); }
    void clear() { v.clear(); }
    T &operator[](int i) { return v[i]; }
    const T &operator[](int i) const { return v[i]; }
    QVector &operator<<(const T &one) { v.push_back(one); return *this; }
};
template <class T> using QList = QVector<T>;
template <class A, class B> struct QPair {
    A first; B second;
    QPair() {}
    QPair(const A &a, const B &b) : first(a), second(b) {}
};
typedef std::string QByteArray;

struct QString;
typedef QVector<QString> QStringList;
struct QString {
    std::string s;
    QString() {}
    QString(const char *t) : s(t) {}
    QString(const std::string &t) : s(t) {}
    std::string toStdString() const { return s; }
    QByteArray toLatin1() const { return s; }
    double toDouble() const { return std::strtod(s.c_str(), nullptr); }
    int toInt() const { return std::atoi(s.c_str()); }
    unsigned toUInt() const { return (unsigned)std::strtoul(s.c_str(), nullptr, 10); }
    static QString number(int n) { return QString(std::to_string(n)); }
    QStringList split(const char *by) const {
        QStringList out;
        size_t from = 0, at;
        while ((at = s.find(by, from)) != std::string::npos) { out << QString(s.substr(from, at - from)); from = at + 1; }
        out << QString(s.substr(from));
        return out;
    }
};
inline bool operator==(const QString &a, const char *b) { return a.s == b; }
inline QString operator+(const QString &a, const QString &b) { return QString(a.s + b.s); }
inline QString operator+(const QString &a, const char *b) { return QString(a.s + b); }

struct QTimeZone {
    std::string id;
    QTimeZone() {}
    explicit QTimeZone(const QByteArray &name) : id(name) {}
    bool isValid() const { return id == "UTC"; }  // the one zone this script names
    static QList<QByteArray> availableTimeZoneIds() { return QList<QByteArray>() << QByteArray("UTC"); }
};
struct QDateTime {
    std::tm t{};
    struct Time { int h; int hour() const { return h; } };
    struct Date { int w, m; int dayOfWeek() const { return w; } int month() const { return m; } };
    void setTimeZone(const QTimeZone &) {}
    void setSecsSinceEpoch(int64_t secs) { std::time_t s = (std::time_t)secs; gmtime_r(&s, &t); }
    Time time() const { return {t.tm_hour}; }
    Date date() const { return {t.tm_wday == 0 ? 7 : t.tm_wday, t.tm_mon + 1}; }  // Qt counts Monday 1 to Sunday 7
};

struct QIODevice { enum { Text = 4 }; };
struct QFile {
    enum { ReadOnly = 1, WriteOnly = 2 };
    std::string name;
    std::fstream io;
    bool skip = false;
    QFile(const QString &n) : name(n.s) {}
    bool open(int mode) {
        // The grids of the first code's own conditions, "-spring" and so on, are not kept.
        skip = (mode & WriteOnly) && name.substr(name.rfind('/') + 1).find('-') != std::string::npos;
        if (skip) return true;
        io.open(name, (mode & WriteOnly) ? std::ios::out | std::ios::trunc : std::ios::in);
        return io.good();
    }
    void close() { if (!skip) io.close(); }
};
struct Precision { int digits; };
inline Precision qSetRealNumberPrecision(int digits) { return {digits}; }
struct QTextStream {
    QFile *f; int digits = 6;
    QTextStream(QFile *file) : f(file) {}
    QString readLine() { std::string line; std::getline(f->io, line); return QString(line); }
    bool atEnd() { return f->io.peek() == EOF; }
    QTextStream &put(const char *t) { if (!f->skip) f->io << t; return *this; }
    QTextStream &operator<<(const char *t) { return put(t); }
    QTextStream &operator<<(int n) { return put(std::to_string(n).c_str()); }
    QTextStream &operator<<(Precision p) { digits = p.digits; return *this; }
    QTextStream &operator<<(double d) { char t[40]; std::snprintf(t, sizeof t, "%.*g", digits, d); return put(t); }
};
struct QDebug {
    template <class T> QDebug &operator<<(const T &) { return *this; }
};
inline QDebug qDebug() { return QDebug(); }
struct QCoreApplication {
    QStringList args;
    QCoreApplication(int argc, char **argv) { for (int i = 0; i < argc; i++) args << QString(argv[i]); }
    QStringList arguments() const { return args; }
};
"""


def _java(name: str) -> str:
    home = os.environ.get("JAVA_HOME")
    return str(Path(home) / "bin" / name) if home else name


def build(work: Path) -> None:
    """The first code's two programs, from its own source."""
    source = work / "source" / "ComputePulse"
    subprocess.run(["git", "clone", "--quiet", FIRST_CODE[0], str(work / "source")], check=True)
    subprocess.run(["git", "-C", str(work / "source"), "checkout", "--quiet", FIRST_CODE[1]], check=True)
    for name in ("qt", "classes"):
        (work / name).mkdir()
    (work / "qt" / "stand_ins.hpp").write_text(QT, encoding="utf-8")
    for name in QT_HEADERS:
        (work / "qt" / name).write_text('#include "stand_ins.hpp"\n', encoding="utf-8")
    (work / "RunPulse.java").write_text(RUN_PULSE, encoding="utf-8")
    scalars = source / "Scalars"
    subprocess.run([os.environ.get("CXX", "c++"), "-std=c++14", "-O2", "-w", "-I", str(work / "qt"), "-I", str(source / "common"), "-I", str(scalars), "-o", str(work / "scalars"),
                    str(scalars / "GenerateScalars.cpp"), str(scalars / "ScalarFunction.cpp"), str(source / "common" / "utils.cpp")], check=True)
    subprocess.run([_java("javac"), "-nowarn", "-encoding", "UTF-8", "-d", str(work / "classes"), "-sourcepath", str(source / "Pulse" / "src"), str(work / "RunPulse.java")], check=True)


def first_code(work: Path, dataset: str) -> list[dict]:
    """The pulses the first code finds in a city's photos."""
    city, bounds = CITIES[dataset]
    out = work / city
    out.mkdir()
    events = gpd.read_parquet(DATASETS / f"{dataset}@1" / "data" / "events.parquet")
    seconds = events["time"].astype("datetime64[s]").astype("int64")
    with open(work / f"{city}.csv", "w", encoding="utf-8") as table:
        table.write("latitude,longitude,epoch\n")  # its reader drops the first line
        table.writelines(f"{y!r},{x!r},{second}\n" for y, x, second in zip(events.geometry.y.tolist(), events.geometry.x.tolist(), seconds.tolist()))
    subprocess.run([str(work / "scalars"), "--input", str(work / f"{city}.csv"), "--name", "flickr", "--space", "0", "1", "--time", "2",
                    "--bound", *bounds.split(), "--timezone", "UTC", "--output", str(out)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run([_java("java"), "-Xmx3g", "-cp", str(work / "classes"), "RunPulse", f"{out}/"], check=True, stdout=subprocess.DEVNULL)
    return json.loads((out / "flickr-features.json").read_text(encoding="utf-8"))["features"]


def recorded(work: Path, dataset: str) -> list[dict]:
    """Both originals' pulses of a city as one list, in Autark's order."""
    with urllib.request.urlopen(f"{AUTARK}/{CITIES[dataset][0]}-features.json", timeout=60) as answer:
        autark = json.load(answer)["features"]
    first = {min(pulse["gridIndex"]): pulse for pulse in first_code(work, dataset)}
    assert first.keys() == {int(pulse["id"]) for pulse in autark}, "the places differ"
    pulses = []
    for pulse in autark:
        old = first[int(pulse["id"])]

        def beats(name, of=pulse["beats"], which=1):
            return np.concatenate([of[resolution[which]][name] for resolution in RESOLUTIONS])

        def old_beats(name):
            return beats(name, old["resolutions"], 0)

        assert (beats("sigMaxTime") == old_beats("sigMaxTime")).all(), f"a significant beat of {pulse['id']} differs"
        assert np.abs(beats("fn") - old_beats("fn")).max() < 1e-6, f"a share of {pulse['id']} differs"
        assert (old_beats("maxTime") <= beats("maxTime")).all(), f"a maximum of {pulse['id']} is in the first code alone"
        bits = {"significant": beats("sigMaxTime"), "maximum": beats("maxTime"), "first_maximum": old_beats("maxTime")}
        pulses.append({"cells": sorted(old["gridIndex"]), "rank": round(pulse["overallRank"], 7),
                       **{name: "".join(map(str, values.tolist())) for name, values in bits.items()},
                       "share": np.rint(beats("fn") * 1e6).astype(int).tolist()})
    return pulses


def main(work: Path) -> None:
    build(work)
    with ThreadPoolExecutor(len(CITIES)) as pool:
        cities = dict(zip(CITIES, pool.map(lambda dataset: recorded(work, dataset), CITIES)))
    lines = [f'"{dataset}": [\n' + ",\n".join(json.dumps(pulse, separators=(",", ":")) for pulse in pulses) + "\n]" for dataset, pulses in cities.items()]
    (HERE / "pulses.json").write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8")
    print({dataset: len(pulses) for dataset, pulses in cities.items()})


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
