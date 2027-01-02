# WRF 4.8.1, WPS 4.7.0 and a one-machine Slurm queue. The image holds programs alone: how the queue is set up and how
# it starts come from the folder beside this file when the container starts, so changing them needs no new image.
# Ubuntu 22.04 for its Slurm, 21.08, which runs in a container without cgroups.
FROM ubuntu:22.04@sha256:f8094bc50f643efc04935a4bc01e4050c7e117cfaefc6653c8215aa876f7762f AS tools

RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      build-essential gfortran git m4 csh tcsh perl file time curl ca-certificates python3 \
      libopenmpi-dev openmpi-bin libnetcdf-dev libnetcdff-dev netcdf-bin libtirpc-dev \
      slurm-wlm munge \
 && rm -rf /var/lib/apt/lists/*

FROM tools

# How many files the compiler works on at once. Each can take 2 GB of memory.
ARG JOBS=4

# WRF looks for NetCDF in one folder with bin, include and lib.
RUN mkdir /opt/netcdf \
 && ln -s /usr/bin /opt/netcdf/bin \
 && ln -s /usr/include /opt/netcdf/include \
 && ln -s /usr/lib/x86_64-linux-gnu /opt/netcdf/lib \
 && test -e /opt/netcdf/lib/libnetcdff.a && test -e /opt/netcdf/include/netcdf.inc
ENV NETCDF=/opt/netcdf NETCDF_classic=1 WRF_DIR=/opt/WRF

# Menu 34 is gfortran with MPI, and 1 is basic nesting. The release holds the code of WRF's submodules, but not the
# links to it. The step that makes them stops when git finds no repository, so it is run here with -i, which goes on.
# One line is added: the driver of MYNN sets cloud water and ice to zero before it fills them, and not snow. Without snow
# in the microphysics, as with Kessler, MYNN then reads what lies in memory, and the run crashes at random.
# The compile script ends well even when it failed, so the programs themselves are looked for.
RUN set -e; cd /opt \
 && curl -fsSL --retry 3 -o wrf.tar.gz https://github.com/wrf-model/WRF/releases/download/v4.8.1/v4.8.1.tar.gz \
 && echo "fe6f13bb1df1e5c2fb56775fe5e152080648e7f0b5feafdcbeae8b68b47a3dde  wrf.tar.gz" | sha256sum -c - \
 && tar xzf wrf.tar.gz && rm wrf.tar.gz && mv WRFV4.8.1 WRF && cd WRF \
 && driver=phys/MYNN-EDMF/WRF/module_bl_mynnedmf_driver.F90 \
 && test "$(grep -c '^ *sqi(k) = zero' $driver)" = 1 && sed -i 's/^\( *\)sqi(k) = zero.*/&\n\1sqs(k) = zero/' $driver \
 && test "$(grep -c '^ *sqs(k) = zero' $driver)" = 1 \
 && printf '34\n1\n' | ./configure \
 && grep -Eq '^DMPARALLEL *= *1' configure.wrf && grep -Eq '^SFC *= *gfortran' configure.wrf \
 && make -i -C phys submodules > links.log 2>&1 \
 && test -e phys/module_bl_mynnedmf.F && test -e phys/module_sf_mynnsfc_driver.F && test -e phys/module_cu_gfl_wrf.F \
 && test -e phys/module_mp_tempo_driver.F90 && test -e run/NoahmpTable.TBL \
 && { ./compile -j "$JOBS" em_real > compile.log 2>&1 || true; } \
 && if [ ! -x main/wrf.exe ] || [ ! -x main/real.exe ]; then grep -nE 'Error|undefined' compile.log | head -40; tail -40 compile.log; exit 1; fi

# Menu 1 is gfortran for one process, which is enough for this step.
RUN set -e; cd /opt \
 && curl -fsSL --retry 3 -o wps.tar.gz https://github.com/wrf-model/WPS/archive/refs/tags/v4.7.0.tar.gz \
 && echo "5232d20d7556338391b66aba45824d4fcd6c42712ebe9325f359f3c6cf043808  wps.tar.gz" | sha256sum -c - \
 && tar xzf wps.tar.gz && rm wps.tar.gz && mv WPS-4.7.0 WPS && cd WPS \
 && printf '1\n' | ./configure --build-grib2-libs \
 && { ./compile > compile.log 2>&1 || true; } \
 && if [ ! -e geogrid.exe ] || [ ! -e ungrib.exe ] || [ ! -e metgrid.exe ]; then grep -nE 'Error|undefined' compile.log | head -40; tail -40 compile.log; exit 1; fi
