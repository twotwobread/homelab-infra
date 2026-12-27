// Offline SDK probe. Never print returned credentials. Not included in the image.
package main

import (
	"context"
	"crypto/x509"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"strings"
	"time"

	"github.com/aws/aws-sdk-go-v2/config"
)

func main() {
	if os.Geteuid() != 65532 || os.Getegid() != 65532 {
		panic("unexpected runtime UID or GID")
	}
	if len(os.Args) == 2 && os.Args[1] == "fixture" {
		// Run the real helper in the provider subprocess, without contacting AWS.
		version, err := exec.Command("/opt/aws/aws_signing_helper", "version").Output()
		if err != nil || strings.TrimSpace(string(version)) != "1.8.7" {
			panic("helper version check failed")
		}
		now := time.Now().UTC()
		if json.NewEncoder(os.Stdout).Encode(map[string]any{
			"Version": 1, "AccessKeyId": fmt.Sprintf("fixture-%d", now.UnixNano()),
			"SecretAccessKey": "fixture-only", "SessionToken": "fixture-only",
			"Expiration": now.Add(4 * time.Second).Format(time.RFC3339),
		}) != nil {
			panic("fixture write failed")
		}
		return
	}
	pool, err := x509.SystemCertPool()
	if err != nil || len(pool.Subjects()) == 0 {
		panic("empty system trust store")
	}
	ctx := context.Background()
	cfg, err := config.LoadDefaultConfig(ctx)
	if err != nil {
		panic("config failed")
	}
	first, err := cfg.Credentials.Retrieve(ctx)
	if err != nil || !first.CanExpire || !strings.HasPrefix(first.AccessKeyID, "fixture-") {
		panic("expected expiring fixture")
	}
	cached, err := cfg.Credentials.Retrieve(ctx)
	if err != nil || first.AccessKeyID != cached.AccessKeyID {
		panic("cache miss before expiration")
	}
	time.Sleep(time.Until(first.Expires) + time.Second)
	next, err := cfg.Credentials.Retrieve(ctx)
	if err != nil || first.AccessKeyID == next.AccessKeyID || !next.Expires.After(first.Expires) {
		panic("provider refresh failed")
	}
	fmt.Println("PASS trust store, helper version, SDK cache and post-expiry refresh (synthetic)")
}
