package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"image"
	_ "image/jpeg"
	_ "image/png"
	"io"
	"net/http"
	"net/url"
	"os"
	"strings"

	"github.com/gin-gonic/gin"
	_ "golang.org/x/image/webp"
)

const maxBackgroundBytes = 20 << 20
const maxBackgroundSide = 3840
const maxBackgroundPixels = 16000000

// Bound concurrent image decoding to limit peak memory during uploads.
var backgroundUploadSlots = make(chan struct{}, 2)

func backgroundDimensionsOK(width, height int) bool {
	return width > 0 && height > 0 && width <= maxBackgroundSide && height <= maxBackgroundSide &&
		int64(width)*int64(height) <= maxBackgroundPixels
}

// Canvas uploads normally use WebP. Check its container and image dimensions
// without decoding an attacker-controlled image into a large pixel buffer.
func webPBackgroundDimensions(data []byte) (int, int, bool) {
	if len(data) < 20 || string(data[:4]) != "RIFF" || string(data[8:12]) != "WEBP" ||
		uint64(binary.LittleEndian.Uint32(data[4:8]))+8 != uint64(len(data)) {
		return 0, 0, false
	}
	var width, height, canvasWidth, canvasHeight int
	var hasICCFlag, hasICC bool
	for offset := 12; offset+8 <= len(data); {
		kind := string(data[offset : offset+4])
		size := int64(binary.LittleEndian.Uint32(data[offset+4 : offset+8]))
		start := int64(offset + 8)
		end := start + size
		if end > int64(len(data)) || end+(size&1) > int64(len(data)) {
			return 0, 0, false
		}
		chunk := data[start:end]
		switch kind {
		case "VP8X":
			if len(chunk) != 10 || chunk[0]&0x02 != 0 || canvasWidth != 0 {
				return 0, 0, false
			}
			hasICCFlag = chunk[0]&0x20 != 0
			canvasWidth = 1 + int(chunk[4]) + int(chunk[5])<<8 + int(chunk[6])<<16
			canvasHeight = 1 + int(chunk[7]) + int(chunk[8])<<8 + int(chunk[9])<<16
		case "VP8 ":
			if width != 0 || len(chunk) < 10 || !bytes.Equal(chunk[3:6], []byte{0x9d, 0x01, 0x2a}) {
				return 0, 0, false
			}
			width = int(binary.LittleEndian.Uint16(chunk[6:8]) & 0x3fff)
			height = int(binary.LittleEndian.Uint16(chunk[8:10]) & 0x3fff)
		case "VP8L":
			if width != 0 || len(chunk) < 5 || chunk[0] != 0x2f {
				return 0, 0, false
			}
			bits := binary.LittleEndian.Uint32(chunk[1:5])
			width, height = int(bits&0x3fff)+1, int((bits>>14)&0x3fff)+1
		case "ICCP":
			// Browser canvas exports may include a color profile.
			if !hasICCFlag || hasICC || len(chunk) == 0 || len(chunk) > 1<<20 {
				return 0, 0, false
			}
			hasICC = true
		case "ALPH":
		default:
			return 0, 0, false
		}
		offset = int(end + (size & 1))
		if offset == len(data) {
			return width, height, width > 0 && height > 0 && hasICC == hasICCFlag &&
				(canvasWidth == 0 || (canvasWidth == width && canvasHeight == height))
		}
	}
	return 0, 0, false
}

func backgroundMediaType(data []byte) (string, bool) {
	if len(data) == 0 || len(data) > maxBackgroundBytes {
		return "", false
	}
	if len(data) >= 12 && string(data[:4]) == "RIFF" {
		w, h, ok := webPBackgroundDimensions(data)
		return "image/webp", ok && backgroundDimensionsOK(w, h)
	}
	config, format, err := image.DecodeConfig(bytes.NewReader(data))
	if err != nil || !backgroundDimensionsOK(config.Width, config.Height) {
		return "", false
	}
	switch format {
	case "jpeg":
		return "image/jpeg", true
	case "png":
		return "image/png", true
	default:
		return "", false
	}
}

func (a *App) backgroundPath() string { return a.opts.PersistencePath + ".background" }

// Background changes require no administrator token. Reject cross-origin browser
// writes so a page on another site cannot change the shared background.
func backgroundWriteOrigin(c *gin.Context) {
	if strings.EqualFold(c.GetHeader("Sec-Fetch-Site"), "cross-site") {
		c.AbortWithStatus(http.StatusForbidden)
		return
	}
	origins := c.Request.Header.Values("Origin")
	if len(origins) > 0 {
		origin, err := url.Parse(origins[0])
		if len(origins) != 1 || err != nil || (origin.Scheme != "http" && origin.Scheme != "https") ||
			origin.Host == "" || !strings.EqualFold(origin.Host, c.Request.Host) || origin.User != nil ||
			origin.Path != "" || origin.RawQuery != "" || origin.Fragment != "" {
			c.AbortWithStatus(http.StatusForbidden)
			return
		}
	}
	c.Next()
}

func (a *App) getBackground(c *gin.Context) {
	a.backgroundMu.RLock()
	defer a.backgroundMu.RUnlock()
	path := a.backgroundPath()
	if _, err := os.Lstat(path); os.IsNotExist(err) {
		c.Status(http.StatusNotFound)
		return
	}
	data, err := secureReadBoundedDocument(path, maxBackgroundBytes)
	if err != nil {
		c.Status(http.StatusInternalServerError)
		return
	}
	mediaType, ok := backgroundMediaType(data)
	if !ok {
		c.Status(http.StatusInternalServerError)
		return
	}
	sum := sha256.Sum256(data)
	etag := `"` + hex.EncodeToString(sum[:]) + `"`
	c.Header("ETag", etag)
	c.Header("Cache-Control", "no-cache")
	if c.GetHeader("If-None-Match") == etag {
		c.Status(http.StatusNotModified)
		return
	}
	c.Data(http.StatusOK, mediaType, data)
}

func validBackgroundImage(data []byte) bool {
	mediaType, ok := backgroundMediaType(data)
	if !ok {
		return false
	}
	decoded, format, err := image.Decode(bytes.NewReader(data))
	if err != nil || !backgroundDimensionsOK(decoded.Bounds().Dx(), decoded.Bounds().Dy()) {
		return false
	}
	return (mediaType == "image/png" && format == "png") ||
		(mediaType == "image/jpeg" && format == "jpeg") ||
		(mediaType == "image/webp" && format == "webp")
}

func (a *App) putBackground(c *gin.Context) {
	select {
	case backgroundUploadSlots <- struct{}{}:
		defer func() { <-backgroundUploadSlots }()
	case <-c.Request.Context().Done():
		return
	}
	reader := http.MaxBytesReader(c.Writer, c.Request.Body, maxBackgroundBytes)
	data, err := io.ReadAll(reader)
	if err != nil {
		c.Status(http.StatusRequestEntityTooLarge)
		return
	}
	if !validBackgroundImage(data) {
		c.Status(http.StatusBadRequest)
		return
	}
	a.backgroundMu.Lock()
	defer a.backgroundMu.Unlock()
	if err := atomicWrite(a.backgroundPath(), data, 0600, false); err != nil {
		c.Status(http.StatusInternalServerError)
		return
	}
	c.Status(http.StatusNoContent)
}

func (a *App) deleteBackground(c *gin.Context) {
	a.backgroundMu.Lock()
	defer a.backgroundMu.Unlock()
	if err := os.Remove(a.backgroundPath()); err != nil && !os.IsNotExist(err) {
		c.Status(http.StatusInternalServerError)
		return
	}
	c.Status(http.StatusNoContent)
}
