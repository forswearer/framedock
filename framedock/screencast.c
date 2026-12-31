/* Keep a KWin PipeWire stream open and print its node id.
 *
 * KWin only offers zkde_screencast_unstable_v1 to a binary whose desktop file
 * lists that interface.  FrameDock itself runs under python3, so this helper
 * is the process KWin actually authorizes.  No portal dialog is involved.
 */
#define _POSIX_C_SOURCE 200809L
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wayland-client.h>

struct output_item {
    struct wl_output *output;
    char name[128];
    struct output_item *next;
};

static struct wl_display *display;
static struct zkde_screencast_holder {
    struct wl_proxy *proxy;
} screencast;
static struct wl_proxy *stream;
static struct output_item *outputs;
static const char *wanted_name;
static uint32_t node_id;
static int stream_ready;
static int stream_failed;
static volatile sig_atomic_t running = 1;

/* Interfaces are declared here so the helper builds with libwayland-dev only. */
static const struct wl_interface stream_interface;
static const struct wl_interface screencast_interface;

static const struct wl_interface *stream_output_types[] = {
    &stream_interface, &wl_output_interface, NULL
};
static const struct wl_interface *destroy_types[] = { NULL };
static const struct wl_message screencast_requests[] = {
    { "stream_output", "nou", stream_output_types },
    { "stream_window", "nsu", NULL },
    { "destroy", "", destroy_types },
    { "stream_virtual_output", "2siifu", NULL },
    { "stream_region", "3iiuufu", NULL },
    { "stream_virtual_output_with_description", "4ssiifu", NULL },
};
static const struct wl_interface screencast_interface = {
    "zkde_screencast_unstable_v1", 6, 6, screencast_requests, 0, NULL
};

static const struct wl_message stream_requests[] = {
    { "close", "", destroy_types },
};
static const struct wl_interface *created_types[] = { NULL };
static const struct wl_interface *failed_types[] = { NULL };
static const struct wl_interface *serial_types[] = { NULL, NULL };
static const struct wl_message stream_events[] = {
    { "closed", "", destroy_types },
    { "created", "u", created_types },
    { "failed", "s", failed_types },
    { "serial", "6uu", serial_types },
};
static const struct wl_interface stream_interface = {
    "zkde_screencast_stream_unstable_v1", 6, 1, stream_requests, 4, stream_events
};

static void on_output_geometry(void *data, struct wl_output *output, int32_t x, int32_t y,
                               int32_t pw, int32_t ph, int32_t subpixel, const char *make,
                               const char *model, int32_t transform)
{
    (void)data; (void)output; (void)x; (void)y; (void)pw; (void)ph;
    (void)subpixel; (void)make; (void)model; (void)transform;
}

static void on_output_mode(void *data, struct wl_output *output, uint32_t flags,
                           int32_t width, int32_t height, int32_t refresh)
{
    (void)data; (void)output; (void)flags; (void)width; (void)height; (void)refresh;
}

static void on_output_done(void *data, struct wl_output *output)
{
    (void)data; (void)output;
}

static void on_output_scale(void *data, struct wl_output *output, int32_t factor)
{
    (void)data; (void)output; (void)factor;
}

static void on_output_name(void *data, struct wl_output *output, const char *name)
{
    struct output_item *item = data;
    (void)output;
    if (name)
        snprintf(item->name, sizeof(item->name), "%s", name);
}

static void on_output_description(void *data, struct wl_output *output, const char *description)
{
    (void)data; (void)output; (void)description;
}

static const struct wl_output_listener output_listener = {
    .geometry = on_output_geometry,
    .mode = on_output_mode,
    .done = on_output_done,
    .scale = on_output_scale,
    .name = on_output_name,
    .description = on_output_description,
};

static void on_stream_closed(void *data, struct wl_proxy *proxy)
{
    (void)data; (void)proxy;
    running = 0;
}

static void on_stream_created(void *data, struct wl_proxy *proxy, uint32_t node)
{
    (void)data; (void)proxy;
    node_id = node;
    stream_ready = 1;
}

static void on_stream_failed(void *data, struct wl_proxy *proxy, const char *error)
{
    (void)data; (void)proxy;
    fprintf(stderr, "screencast failed: %s\n", error ? error : "unknown");
    stream_failed = 1;
}

static void on_stream_serial(void *data, struct wl_proxy *proxy, uint32_t hi, uint32_t lo)
{
    (void)data; (void)proxy; (void)hi; (void)lo;
}

static const void *stream_listener[] = {
    (void *)on_stream_closed,
    (void *)on_stream_created,
    (void *)on_stream_failed,
    (void *)on_stream_serial,
};

static void on_registry_global(void *data, struct wl_registry *registry, uint32_t name,
                               const char *interface, uint32_t version)
{
    (void)data;
    if (strcmp(interface, "zkde_screencast_unstable_v1") == 0) {
        uint32_t bind = version < 6 ? version : 6;
        screencast.proxy = wl_registry_bind(registry, name, &screencast_interface, bind);
    } else if (strcmp(interface, "wl_output") == 0) {
        struct output_item *item = calloc(1, sizeof(*item));
        uint32_t bind = version < 4 ? version : 4;
        if (!item)
            return;
        item->output = wl_registry_bind(registry, name, &wl_output_interface, bind);
        wl_output_add_listener(item->output, &output_listener, item);
        item->next = outputs;
        outputs = item;
    }
}

static void on_registry_remove(void *data, struct wl_registry *registry, uint32_t name)
{
    (void)data; (void)registry; (void)name;
}

static const struct wl_registry_listener registry_listener = {
    .global = on_registry_global,
    .global_remove = on_registry_remove,
};

static struct wl_output *pick_output(void)
{
    struct output_item *item;
    if (wanted_name) {
        for (item = outputs; item; item = item->next) {
            if (strcmp(item->name, wanted_name) == 0)
                return item->output;
        }
    }
    return outputs ? outputs->output : NULL;
}

static void on_signal(int sig)
{
    (void)sig;
    running = 0;
}

int main(int argc, char **argv)
{
    struct wl_registry *registry;
    struct wl_output *output;
    int i;

    for (i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--output") == 0 && i + 1 < argc)
            wanted_name = argv[++i];
    }

    display = wl_display_connect(NULL);
    if (!display) {
        fprintf(stderr, "no wayland display\n");
        return 1;
    }
    registry = wl_display_get_registry(display);
    wl_registry_add_listener(registry, &registry_listener, NULL);
    wl_display_roundtrip(display);
    wl_display_roundtrip(display);

    if (!screencast.proxy) {
        fprintf(stderr, "kwin screencast is not available\n");
        return 2;
    }
    output = pick_output();
    if (!output) {
        fprintf(stderr, "no output to record\n");
        return 3;
    }

    stream = wl_proxy_marshal_flags(
        screencast.proxy, 0, &stream_interface,
        wl_proxy_get_version(screencast.proxy), 0, NULL, output, 2u);
    if (!stream) {
        fprintf(stderr, "could not start screencast\n");
        return 4;
    }
    wl_proxy_add_listener(stream, (void (**)(void))stream_listener, NULL);

    for (i = 0; i < 50 && !stream_ready && !stream_failed; i++) {
        if (wl_display_roundtrip(display) < 0)
            break;
    }
    if (!stream_ready) {
        fprintf(stderr, "screencast did not start\n");
        return 5;
    }

    printf("READY %u\n", node_id);
    fflush(stdout);

    signal(SIGINT, on_signal);
    signal(SIGTERM, on_signal);
    while (running) {
        if (wl_display_dispatch(display) < 0)
            break;
    }

    if (stream)
        wl_proxy_marshal_flags(stream, 0, NULL, wl_proxy_get_version(stream), WL_MARSHAL_FLAG_DESTROY);
    wl_display_disconnect(display);
    return 0;
}
